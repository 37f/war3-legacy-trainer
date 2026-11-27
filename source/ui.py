"""Independent white-tab UI for the narrowly scoped Legacy 1.29.2 trainer.

All backend calls run on one worker. Tk widgets and hotkey edges stay on the UI
thread; offline checks never import the backend or attach to a process.
"""
import argparse
import ctypes
import json
import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from legacy_catalog import choice_code, display_choices, load_catalog


TARGET = r'E:\Games\Warcraft III (Legacy)\Warcraft III.exe'
RESOURCE_LABELS = [('gold', '金币'), ('lumber', '木材'), ('food_used', '已用人口'), ('food_cap', '人口上限')]
FORMATIONS = {'全部落在鼠标点': 'source', '方阵': 'square', '圆环': 'ring', '直线': 'line', '分散': 'scatter'}
ARMY_SCOPES = {'全部单位': 'all', '仅英雄': 'heroes', '仅非英雄': 'nonheroes'}
ELEPHANT_ACTIONS = (
    ('瞬间爆炸目标单位', 'Ctrl+W', 0x57, 'explode_selected', ()),
    ('开图', 'Home', 0x24, 'set_map_revealed', (True,)),
    ('关图', 'End', 0x23, 'set_map_revealed', (False,)),
    ('无敌', 'Ctrl+E', 0x45, 'set_selected_invulnerable', (True,)),
    ('取消无敌', 'Ctrl+R', 0x52, 'set_selected_invulnerable', (False,)),
    ('重置冷却', 'Ctrl+Z', 0x5A, 'reset_selected_cooldown', ()),
    ('复制背包物品', 'Ctrl+D', 0x44, 'duplicate_selected_inventory', ()),
)
EXTENDED_ACTIONS = (
    ('丢弃背包物品', 'Ctrl+T', 0x54, 'drop_selected_inventory', ()),
    ('添加装备', 'Ctrl+Y', 0x59, 'add_selected_item', ('item',)),
    ('设置物品次数', 'Ctrl+F', 0x46, 'set_selected_item_charges', ('charges',)),
    ('设置大小', 'Ctrl+P', 0x50, 'set_selected_scale', ('scale',)),
    ('添加技能', 'Ctrl+G', 0x47, 'add_selected_ability', ('ability',)),
    ('设置技能等级', 'Ctrl+H', 0x48, 'set_selected_ability_level', ('ability', 'level')),
    ('移除技能', 'Ctrl+J', 0x4A, 'remove_selected_ability', ('ability',)),
    ('切换所属玩家控制权', 'Ctrl+I', 0x49, 'toggle_selected_player_control', ()),
    ('全光环', 'Ctrl+Num1', 0x61, 'add_standard_auras', ()),
    ('全被动', 'Ctrl+Num2', 0x62, 'add_standard_passives', ()),
    ('防止失败', 'Ctrl+Num3', 0x63, 'enable_no_defeat', ()),
    ('呼叫增援', 'Ctrl+Num4', 0x64, 'call_reinforcement', ('unit',)),
    ('请大象赐予装备', 'Ctrl+Num5', 0x65, 'grant_preset_item', ('preset_item',)),
    ('获得科技', 'Ctrl+Num6', 0x66, 'grant_preset_tech', ('tech',)),
)
REVIVE_PART_KEYS = {ord('F'): 1, ord('H'): 2}


class ReviveShortcut:
    def __init__(self):
        self.pending = 0
        self.consumed = False

    def suspend(self, letters=0):
        self.pending = 0
        self.consumed = bool(letters)

    def update(self, letters, ctrl):
        # A single-letter shortcut fires on release so either letter can
        # become part of the three-key chord without an early write.
        if self.consumed:
            if not letters:
                self.consumed = False
            return 0
        active = letters if ctrl else 0
        if active == 3:
            self.suspend(letters)
            return 4
        released = self.pending & ~active
        self.pending = active
        return released


class TrainerWindow:
    def __init__(self, root, *, offline=False, target_path=TARGET):
        self.root, self.offline, self.target_path = root, offline, target_path
        self.backend = None
        self.jobs, self.results = queue.Queue(), queue.Queue()
        self.data, self.pid, self.busy, self.closing = {}, 0, False, False
        self.selected_slot, self.held = None, set()
        self.revive_shortcut = ReviveShortcut()
        self.buttons, self.connected_buttons = [], []
        self.status = tk.StringVar(value='离线界面检查，不连接游戏' if offline else '请先进入 Legacy 地图，再连接游戏。')
        self.identity = tk.StringVar(value='未连接 · 仅适配 Legacy 1.29.2')
        self.hotkeys = tk.BooleanVar(value=False)
        self.custom_level, self.custom_stats = tk.BooleanVar(), tk.BooleanVar()
        self.level = tk.StringVar(value='1')
        self.stats = [tk.StringVar(value='20') for _ in range(3)]
        self.resource_values = {key: tk.StringVar(value='0') for key, _ in RESOURCE_LABELS}
        self.add_amount = tk.StringVar(value='10000')
        self.owner_mode = tk.StringVar(value='self')
        self.owner_player = tk.StringVar()
        self.owner_choices = {}
        self.clone_count = tk.StringVar(value='10')
        self.formation = tk.StringVar(value='全部落在鼠标点')
        self.formation_gap = tk.StringVar(value='128')
        self.replace_id = tk.StringVar(value='zhyd')
        self.teleport_mode = tk.StringVar(value='cursor')
        self.teleport_x, self.teleport_y = tk.StringVar(), tk.StringVar()
        self.army_scope = tk.StringVar(value='全部单位')
        self.include_buildings = tk.BooleanVar(value=False)
        self.extended_values = {key: tk.StringVar(value=value) for key, value in (
            ('item', 'ckng'), ('charges', '999'), ('scale', '1.5'), ('ability', 'AOsh'),
            ('level', '1'), ('unit', 'hcth'), ('preset_item', 'amrc'), ('tech', 'Rost'),
        )}
        self.classic_catalog = {}
        self.classic_catalog_loaded = False
        self.classic_map = None
        self.classic_player = tk.StringVar()
        self.classic_players = {}
        self.catalog_status = tk.StringVar(value='选择经典进阶页后加载本机资料。')
        self.classic_object_values = {key:tk.StringVar(value=value) for key,value in
                                      (('units','hfoo'),('items','phea'),('abilities','AHhb'))}
        self._make_window()
        self._make_hotkey_api()
        if not offline:
            threading.Thread(target=self._worker, name='Legacy trainer worker', daemon=True).start()
        root.after(60, self._drain_results)
        root.after(60, self._poll_hotkeys)
        root.protocol('WM_DELETE_WINDOW', self.close)

    def _make_window(self):
        root = self.root
        root.title('魔兽争霸 III Legacy 1.29.2 修改器 v0.3.1')
        root.geometry('980x740'); root.minsize(800, 620)
        style = ttk.Style(root)
        if 'vista' in style.theme_names(): style.theme_use('vista')
        root.columnconfigure(0, weight=1); root.rowconfigure(1, weight=1)
        top = ttk.Frame(root, padding=10); top.grid(row=0, column=0, sticky='ew')
        self.connect_button = self._button(top, '连接 Legacy 1.29.2', lambda: self._enqueue('connect', (), '连接'), connected=False)
        self.connect_button.pack(side='left')
        self._button(top, '读取／刷新（F5）', lambda: self._enqueue('snapshot', (), '读取')).pack(side='left', padx=8)
        ttk.Checkbutton(top, text='启用游戏内快捷键', variable=self.hotkeys).pack(side='left', padx=8)
        ttk.Label(top, textvariable=self.identity).pack(side='right')
        self.tabs = ttk.Notebook(root); self.tabs.grid(row=1, column=0, sticky='nsew', padx=10)
        resource_tab, unit_tab, clone_tab, elephant_tab, extended_tab, self.classic_tab = (
            ttk.Frame(self.tabs, padding=12) for _ in range(6))
        self.tabs.add(resource_tab, text='玩家资源'); self.tabs.add(unit_tab, text='选中单位与英雄')
        self.tabs.add(clone_tab, text='复制与替换')
        self.tabs.add(elephant_tab, text='大象功能')
        self.tabs.add(extended_tab, text='大象扩展')
        self.tabs.add(self.classic_tab, text='经典进阶')
        self._make_resources(resource_tab); self._make_units(unit_tab); self._make_clone(clone_tab)
        self._make_elephant(elephant_tab)
        self._make_extended(extended_tab)
        self._make_classic(self.classic_tab)
        self.tabs.bind('<<NotebookTabChanged>>', self._on_classic_tab)
        bottom = ttk.Frame(root, padding=10); bottom.grid(row=2, column=0, sticky='ew')
        ttk.Label(bottom, text='快捷键仅在已连接的 Legacy 游戏位于前台时生效；默认关闭。').pack(anchor='w')
        ttk.Label(bottom, text='F5 读取　Ctrl+空格 生命魔法全满　Ctrl+Q 英雄等级　Alt+Q 永久三围　Ctrl+L 增加金币木材').pack(anchor='w', pady=(3, 6))
        ttk.Label(bottom, text='Ctrl+B 复制　Ctrl+A 复制给自己　Ctrl+N 大量复制　Ctrl+U+8 替换单位　Ctrl+X 瞬间移动').pack(anchor='w', pady=(0, 6))
        ttk.Label(bottom, textvariable=self.status, wraplength=930, foreground='#174875').pack(anchor='w')
        self._set_busy(False)

    def _button(self, parent, text, command, *, connected=True):
        button = ttk.Button(parent, text=text, command=command)
        self.buttons.append(button)
        if connected: self.connected_buttons.append(button)
        return button

    def _table(self, parent, columns, widths, height):
        frame = ttk.Frame(parent); frame.columnconfigure(0, weight=1); frame.rowconfigure(0, weight=1)
        tree = ttk.Treeview(frame, columns=[key for key, _ in columns], show='headings', height=height, selectmode='browse')
        for (key, label), width in zip(columns, widths):
            tree.heading(key, text=label); tree.column(key, width=width, minwidth=45, anchor='center')
        vertical = ttk.Scrollbar(frame, orient='vertical', command=tree.yview)
        horizontal = ttk.Scrollbar(frame, orient='horizontal', command=tree.xview)
        tree.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky='nsew'); vertical.grid(row=0, column=1, sticky='ns'); horizontal.grid(row=1, column=0, sticky='ew')
        return frame, tree

    def _make_resources(self, tab):
        tab.columnconfigure(0, weight=1); tab.rowconfigure(1, weight=1)
        ttk.Label(tab, text='选中下表玩家，再设置其资源；“本地玩家”仅标识游戏当前玩家。').grid(row=0, column=0, sticky='w', pady=(0, 8))
        frame, self.players = self._table(tab, [('slot', '玩家'), ('local', '本地玩家')] + RESOURCE_LABELS, [180, 100, 135, 135, 135, 135], 12)
        frame.grid(row=1, column=0, sticky='nsew')
        self.players.bind('<<TreeviewSelect>>', self._select_player)
        fields = ttk.LabelFrame(tab, text='设置选中玩家的资源', padding=10); fields.grid(row=2, column=0, sticky='ew', pady=10)
        for row, (key, label) in enumerate(RESOURCE_LABELS):
            ttk.Label(fields, text=label).grid(row=row, column=0, sticky='w', padx=5, pady=4)
            ttk.Entry(fields, textvariable=self.resource_values[key], width=20).grid(row=row, column=1, sticky='w', padx=5)
            self._button(fields, '设置'+label, lambda key=key: self._set_resource(key)).grid(row=row, column=2, padx=5)
        ttk.Label(fields, text='增加金币与木材').grid(row=0, column=3, sticky='w', padx=(35, 5))
        ttk.Entry(fields, textvariable=self.add_amount, width=16).grid(row=0, column=4, padx=5)
        self._button(fields, '增加（Ctrl+L）', self._add_resources).grid(row=1, column=3, columnspan=2, padx=(35, 5), sticky='w')

    def _make_units(self, tab):
        tab.columnconfigure(0, weight=1); tab.rowconfigure(1, weight=1)
        ttk.Label(tab, text='显示游戏当前选中单位；补满和英雄操作针对当前选择，非英雄会跳过。').grid(row=0, column=0, sticky='w', pady=(0, 8))
        columns = [('type_id', '单位ID'), ('owner', '所属玩家'), ('hp', '生命／上限'), ('mp', '魔法／上限'), ('level', '英雄等级'), ('str', '永久力量'), ('agi', '永久敏捷'), ('int', '永久智力')]
        frame, self.units = self._table(tab, columns, [90, 80, 145, 145, 90, 85, 85, 85], 9)
        frame.grid(row=1, column=0, sticky='nsew')
        self._button(tab, '单位生命魔法全满（Ctrl+空格）', lambda: self._enqueue('fill_selected', (), '补满生命魔法')).grid(row=2, column=0, sticky='w', pady=10)
        hero = ttk.LabelFrame(tab, text='英雄等级与永久三围', padding=12); hero.grid(row=3, column=0, sticky='ew')
        ttk.Checkbutton(hero, text='使用自定义等级', variable=self.custom_level, command=self._update_custom).grid(row=0, column=0, sticky='w', pady=5)
        self.level_entry = ttk.Entry(hero, textvariable=self.level, width=12); self.level_entry.grid(row=0, column=1, padx=8)
        self._button(hero, '应用英雄等级（Ctrl+Q）', self._hero_level).grid(row=0, column=2, sticky='w', padx=8)
        ttk.Label(hero, text='未勾选：每次增加1级').grid(row=1, column=0, columnspan=3, sticky='w', pady=(0, 8))
        ttk.Checkbutton(hero, text='使用自定义永久三围', variable=self.custom_stats, command=self._update_custom).grid(row=2, column=0, sticky='w')
        self.stat_entries = []
        for row, (label, variable) in enumerate(zip(('力量', '敏捷', '智力'), self.stats), 3):
            ttk.Label(hero, text=label).grid(row=row, column=0, sticky='e', pady=4)
            entry = ttk.Entry(hero, textvariable=variable, width=12); entry.grid(row=row, column=1, padx=8)
            self.stat_entries.append(entry)
        self._button(hero, '应用永久三围（Alt+Q）', self._hero_stats).grid(row=3, column=2, sticky='w', padx=8)
        ttk.Label(hero, text='未勾选：力量、敏捷、智力各增加2点').grid(row=4, column=2, rowspan=2, sticky='w', padx=8)
        self._update_custom()

    def _update_custom(self):
        self.level_entry.configure(state='normal' if self.custom_level.get() else 'disabled')
        for entry in self.stat_entries: entry.configure(state='normal' if self.custom_stats.get() else 'disabled')

    def _make_clone(self, tab):
        tab.columnconfigure(0, weight=1)
        ttk.Label(tab, text='复制与替换会创建游戏对象，建议先保存；替换会移除旧单位，地图脚本对旧单位的引用无法通用迁移。',
            wraplength=880).grid(row=0, column=0, sticky='w', pady=(0, 16))
        ownership = ttk.LabelFrame(tab, text='复制归属', padding=12)
        ownership.grid(row=1, column=0, sticky='ew')
        for row, (value, label) in enumerate((('self', '给自己（默认）'), ('selected', '给选中单位所属玩家'), ('player', '给指定玩家'))):
            ttk.Radiobutton(ownership, text=label, value=value, variable=self.owner_mode,
                command=self._update_owner_mode).grid(row=row, column=0, sticky='w', pady=6)
        self.owner_combo = ttk.Combobox(ownership, textvariable=self.owner_player, values=(), width=34, state='disabled')
        self.owner_combo.grid(row=2, column=1, sticky='w', padx=12)
        ttk.Label(ownership, text='指定玩家列表会随读取结果更新，包括当前地图的特殊中立槽位。', wraplength=800).grid(
            row=3, column=0, columnspan=2, sticky='w', pady=(8, 0))
        clone = ttk.LabelFrame(tab, text='复制当前选中单位', padding=12)
        clone.grid(row=2, column=0, sticky='ew', pady=14)
        self._button(clone, '复制单位（Ctrl+B）', lambda: self._clone(False)).grid(row=0, column=0, sticky='w')
        self._button(clone, '复制给自己（Ctrl+A）', self._clone_self).grid(row=0, column=1, padx=12, sticky='w')
        ttk.Label(clone, text='每个选中单位的复制数量').grid(row=1, column=0, sticky='w', pady=(16, 4))
        ttk.Spinbox(clone, from_=1, to=200, textvariable=self.clone_count, width=10).grid(row=1, column=1, padx=12, sticky='w', pady=(16, 4))
        self._button(clone, '大量复制（Ctrl+N）', lambda: self._clone(True)).grid(row=1, column=2, sticky='w', pady=(16, 4))
        ttk.Label(clone, text='大量复制阵型').grid(row=2, column=0, sticky='w', pady=(10, 4))
        modes = ttk.Combobox(clone, textvariable=self.formation, values=tuple(FORMATIONS), width=14, state='readonly')
        modes.grid(row=2, column=1, sticky='w', padx=12)
        spacing = ttk.Frame(clone)
        spacing.grid(row=2, column=2, sticky='w')
        ttk.Label(spacing, text='间距').pack(side='left', padx=(0, 6))
        self.spacing = ttk.Spinbox(spacing, from_=32, to=2048, textvariable=self.formation_gap, width=8, state='disabled')
        self.spacing.pack(side='left')
        modes.bind('<<ComboboxSelected>>', lambda _event: self.spacing.configure(state='disabled' if self.formation.get() == '全部落在鼠标点' else 'normal'))
        ttk.Label(clone, text='点按钮后有 3 秒回到游戏并指向地面。方阵等阵型以鼠标点为中心，需单选源单位。一次最多创建 200 个单位。', wraplength=720).grid(
            row=3, column=0, columnspan=3, sticky='w', pady=(8, 0))
        replace = ttk.LabelFrame(tab, text='替换当前选中单位', padding=12)
        replace.grid(row=3, column=0, sticky='ew')
        ttk.Label(replace, text='新单位ID').grid(row=0, column=0, sticky='w')
        ttk.Entry(replace, textvariable=self.replace_id, width=14).grid(row=0, column=1, padx=12, sticky='w')
        self._button(replace, '替换单位（Ctrl+U+8）', self._replace).grid(row=0, column=2, sticky='w')
        ttk.Label(replace, text='填写4位ASCII字母或数字，区分大小写；默认zhyd。替换保持源单位所属玩家，不使用上面的复制归属选择。',
            wraplength=800).grid(row=1, column=0, columnspan=3, sticky='w', pady=(10, 0))

    def _make_elephant(self, tab):
        tab.columnconfigure(0, weight=1)
        move = ttk.LabelFrame(tab, text='瞬间移动', padding=8)
        move.grid(row=0, column=0, sticky='ew')
        ttk.Radiobutton(move, text='鼠标指向的地面', variable=self.teleport_mode, value='cursor',
                        command=self._update_teleport).grid(row=0, column=0, columnspan=2, sticky='w', pady=3)
        ttk.Radiobutton(move, text='指定地图坐标', variable=self.teleport_mode, value='coords',
                        command=self._update_teleport).grid(row=1, column=0, sticky='w', pady=3)
        self.coordinate_entries = []
        for column, (label, variable) in enumerate((('X', self.teleport_x), ('Y', self.teleport_y)), 1):
            ttk.Label(move, text=label).grid(row=1, column=column*2-1, padx=(12, 4))
            entry = ttk.Entry(move, textvariable=variable, width=11)
            entry.grid(row=1, column=column*2, sticky='w')
            self.coordinate_entries.append(entry)
        self._button(move, '瞬间移动选中单位（Ctrl+X）', self._teleport).grid(
            row=0, column=2, columnspan=3, sticky='w', pady=3)
        ttk.Label(move, text='Ctrl+X 使用游戏内鼠标位置。支持普通单位与建筑。点按钮后有 3 秒回到游戏并指向目标。建筑请选空旷地面。',
                  wraplength=715).grid(row=2, column=0, columnspan=5, sticky='w')
        self._update_teleport()

        actions = ttk.LabelFrame(tab, text='单位与地图操作', padding=8)
        actions.grid(row=1, column=0, sticky='ew', pady=(8, 0))
        self.elephant_buttons = []
        for index, (label, key_name, _, method, args) in enumerate(ELEPHANT_ACTIONS):
            button = self._button(actions, f'{label}（{key_name}）',
                lambda method=method, args=args, label=label: self._enqueue(method, args, label))
            button.grid(row=index//4, column=index%4, sticky='ew', padx=(0, 6), pady=3)
            self.elephant_buttons.append(button)
        ttk.Label(actions, text='爆炸会使选中单位立即死亡。复制物品优先放入空格，背包已满时落在单位脚边。',
                  wraplength=715).grid(row=2, column=0, columnspan=4, sticky='w', pady=(3, 0))

        army = ttk.LabelFrame(tab, text='部队', padding=8)
        army.grid(row=2, column=0, sticky='ew', pady=(8, 0))
        ttk.Label(army, text='在游戏中选择同一玩家的单位，操作该玩家的全军。').grid(row=0, column=0, columnspan=3, sticky='w')
        ttk.Label(army, text='范围').grid(row=1, column=0, sticky='w', pady=4)
        ttk.Combobox(army, textvariable=self.army_scope, values=tuple(ARMY_SCOPES), width=15,
                     state='readonly').grid(row=1, column=1, sticky='w')
        ttk.Checkbutton(army, text='冻结时包含建筑', variable=self.include_buildings).grid(row=1, column=2, sticky='w', padx=8)
        self._button(army, '全军生命魔法补满', lambda: self._enqueue(
            'fill_army', (ARMY_SCOPES[self.army_scope.get()],), '全军补满')).grid(row=2, column=0, sticky='w', padx=(0, 8))
        self._button(army, '冻结部队', lambda: self._enqueue(
            'freeze_army', (ARMY_SCOPES[self.army_scope.get()], self.include_buildings.get()), '冻结部队')).grid(row=2, column=1, sticky='w')
        self._button(army, '恢复本次连接冻结的部队', lambda: self._enqueue(
            'restore_army', (), '恢复部队')).grid(row=2, column=2, sticky='w', padx=8)
        self.elephant_last_control = ttk.Label(army, text='冻结记录仅在当前连接有效。请在换图、读档、重新连接或退出前恢复部队。',
                                               wraplength=715)
        self.elephant_last_control.grid(row=3, column=0, columnspan=3, sticky='w', pady=(4, 0))

    def _make_extended(self, tab):
        tab.columnconfigure(0, weight=1)
        groups = (
            ('背包与单位', (('物品 ID', 'item'), ('使用次数', 'charges'), ('大小倍率', 'scale')), range(4)),
            ('技能与控制', (('技能 ID', 'ability'), ('等级', 'level')), range(4, 8)),
            ('组合与预设', (('增援单位 ID', 'unit'), ('预设装备 ID', 'preset_item'), ('科技 ID', 'tech')), range(8, 14)),
        )
        self.extended_buttons = []
        for index, (name, fields, actions) in enumerate(groups):
            frame = ttk.LabelFrame(tab, text=name, padding=8)
            frame.grid(row=index, column=0, sticky='ew', pady=(0, 6))
            inputs = ttk.Frame(frame)
            inputs.grid(row=0, column=0, columnspan=4, sticky='w', pady=(0, 4))
            for label, key in fields:
                ttk.Label(inputs, text=label).pack(side='left', padx=(0, 4))
                ttk.Entry(inputs, textvariable=self.extended_values[key], width=8).pack(side='left', padx=(0, 12))
            for position, action in enumerate(actions):
                label, key, _, _, _ = EXTENDED_ACTIONS[action]
                button = self._button(frame, f'{label}（{key}）',
                    lambda action=action: self._run_extended(action))
                button.grid(row=1+position//4, column=position%4, sticky='ew', padx=(0, 5), pady=2)
                self.extended_buttons.append(button)
        self.extended_help = ttk.Label(tab, text='Num1～Num6 使用数字小键盘，请打开 Num Lock。增援按钮给你 3 秒回到游戏并指向目标。',
                                       wraplength=715)
        self.extended_help.grid(row=3, column=0, sticky='w')

    def _run_extended(self, index, hotkey=False):
        label, _, _, method, fields = EXTENDED_ACTIONS[index]
        def submit():
            args = tuple(self.extended_values[field].get().strip() for field in fields)
            if method == 'set_selected_item_charges':
                args = (self._integer(self.extended_values['charges'], '使用次数', 1, 1_000_000_000),)
            if method == 'set_selected_ability_level':
                args = (args[0], self._integer(self.extended_values['level'], '等级', 1, 255))
            if method == 'call_reinforcement':
                self._mouse_submit(method, args, label, hotkey=hotkey)
            else:
                self._enqueue(method, args, label)
        self._with_input(submit)

    def _make_classic(self, tab):
        tab.columnconfigure(0, weight=1)
        self.classic_buttons = []
        selected = ttk.LabelFrame(tab, text='当前选中单位', padding=8)
        selected.grid(row=0, column=0, sticky='ew', pady=(0, 6))
        for column,(label,method) in enumerate((
            ('英雄满级','max_selected_hero_level'),('英雄技能点 +1','add_selected_skill_point'),
            ('升级所带技能','upgrade_selected_abilities'),('删除选中单位','delete_selected_units'),
        )):
            button = self._button(selected, label,
                lambda method=method,label=label:self._enqueue(method, (), label))
            button.grid(row=0, column=column, sticky='ew', padx=(0, 6))
            self.classic_buttons.append(button)

        objects = ttk.LabelFrame(tab, text='选择游戏对象', padding=8)
        objects.grid(row=1, column=0, sticky='ew', pady=(0, 6))
        self.classic_boxes = {}
        for row,(kind,label,action,method) in enumerate((
            ('units','单位','创建单位到鼠标位置','call_reinforcement'),
            ('items','物品','创建物品到鼠标位置','create_ground_item'),
            ('abilities','技能','添加所选技能','add_selected_ability'),
        )):
            ttk.Label(objects, text=label).grid(row=row, column=0, sticky='w', padx=(0, 6))
            combo = ttk.Combobox(objects, textvariable=self.classic_object_values[kind], width=34)
            combo.grid(row=row, column=1, sticky='ew', pady=2)
            self.classic_boxes[kind] = combo
            button = self._button(objects, action, lambda kind=kind,method=method,action=action:
                self._classic_object(kind, method, action))
            button.grid(row=row, column=2, sticky='ew', padx=6)
            self.classic_buttons.append(button)
        self._button(objects, '加载地图资料…', self._select_catalog_map, connected=False).grid(
            row=0, column=3, sticky='ew')
        self._button(objects, '使用经典资料', lambda:self._update_catalog(), connected=False).grid(
            row=1, column=3, sticky='ew')
        ttk.Label(objects, textvariable=self.catalog_status, wraplength=690).grid(
            row=3, column=0, columnspan=4, sticky='w', pady=(4, 0))

        players = ttk.LabelFrame(tab, text='指定玩家', padding=8)
        players.grid(row=2, column=0, sticky='ew', pady=(0, 6))
        self.classic_player_box = ttk.Combobox(players, textvariable=self.classic_player, width=12, state='readonly')
        self.classic_player_box.grid(row=0, column=0, sticky='w', padx=(0, 6))
        for column,(label,method) in enumerate((
            ('升级所有科技','max_player_tech'),('补满金币木材和食物','fill_player_resources'),
            ('复活阵亡英雄（Ctrl+F+H）','revive_player_heroes'),
        ),1):
            button = self._button(players, label,
                lambda method=method,label=label:self._classic_player_action(method, label))
            button.grid(row=0, column=column, sticky='ew', padx=(0, 6))
            self.classic_buttons.append(button)
        self.classic_help = ttk.Label(tab, text='对象可按名称选择或输入 4 位 ID。点击创建或复活后，请在 3 秒内回到游戏并指向目标。',
                                      wraplength=715)
        self.classic_help.grid(row=3, column=0, sticky='w')

    def _on_classic_tab(self, _event=None):
        if not self.classic_catalog_loaded and self.tabs.select()==str(self.classic_tab):
            self._update_catalog()

    def _update_catalog(self, map_path=None):
        self.classic_catalog_loaded = True
        try:
            catalog = load_catalog(Path(self.target_path).parent, map_path)
        except (OSError,ValueError) as exc:
            self.catalog_status.set(str(exc))
            return
        self.classic_catalog = catalog
        self.classic_map = map_path
        for kind,combo in self.classic_boxes.items():
            values = display_choices(catalog[kind])
            combo.configure(values=values)
            selected = self.classic_object_values[kind].get()
            try:code = choice_code(selected)
            except ValueError:continue
            name = catalog[kind].get(code,code)
            self.classic_object_values[kind].set(f'{name} [{code}]' if name!=code else code)
        label = Path(map_path).name if map_path else '经典资料'
        self.catalog_status.set(f'{label} · {len(catalog["tech"])} 项科技')

    def _select_catalog_map(self):
        path = filedialog.askopenfilename(parent=self.root, title='选择当前地图资料',
                                          filetypes=[('Warcraft III 地图','*.w3x *.w3m')])
        if path:self._update_catalog(path)

    def _classic_object(self, kind, method, title):
        def submit():
            code = choice_code(self.classic_object_values[kind].get())
            if kind=='abilities':
                self._enqueue(method, (code,), title)
            else:
                self._mouse_submit(method, (code,), title, hotkey=False)
        self._with_input(submit)

    def _classic_player_action(self, method, title, *, hotkey=False):
        def submit():
            slot = self.classic_players.get(self.classic_player.get())
            if slot is None:raise ValueError('请选择一个已启用的玩家。')
            args = (slot,)
            if method=='max_player_tech':
                if not self.classic_catalog:raise ValueError('请先加载经典版或当前地图资料。')
                args += (tuple(self.classic_catalog['tech']),)
            if method=='revive_player_heroes':
                self._mouse_submit(method, args, title, hotkey=hotkey)
            else:
                self._enqueue(method, args, title)
        self._with_input(submit)

    def _update_teleport(self):
        state = 'normal' if self.teleport_mode.get() == 'coords' else 'disabled'
        for entry in self.coordinate_entries:
            entry.configure(state=state)

    def _mouse_submit(self, method, args, title, *, hotkey):
        if hotkey:
            self._enqueue(method, args, title)
            return
        if not self.pid or self.busy or self.closing or self.offline: return
        self._set_busy(True)
        self.status.set('请在 3 秒内回到游戏并将鼠标指向目标地面。')
        def fire():
            if self.closing: return
            self._set_busy(False)
            self._enqueue(method, args, title)
        self.root.after(3000, fire)

    def _teleport(self, hotkey=False):
        def submit():
            if not hotkey and self.teleport_mode.get() == 'coords':
                args = (self._integer(self.teleport_x, 'X 坐标', -32768, 32768),
                        self._integer(self.teleport_y, 'Y 坐标', -32768, 32768))
                self._enqueue('teleport_selected', args, '瞬间移动')
            else:
                self._mouse_submit('teleport_selected', (), '瞬间移动', hotkey=hotkey)
        self._with_input(submit)

    def _update_owner_mode(self):
        enabled = self.owner_mode.get() == 'player' and bool(self.owner_choices)
        self.owner_combo.configure(state='readonly' if enabled else 'disabled')

    def _clone_owner(self):
        mode = self.owner_mode.get()
        if mode not in ('self', 'selected', 'player'): raise ValueError('请选择有效的复制归属方式')
        if mode != 'player': return mode, 0
        if self.owner_player.get() not in self.owner_choices: raise ValueError('请先读取玩家列表，再选择指定玩家')
        return mode, self.owner_choices[self.owner_player.get()]

    def _clone(self, mass, hotkey=False):
        def submit():
            count = self._integer(self.clone_count, '复制数量', 1, 200) if mass else 1
            mode, player = self._clone_owner()
            formation = FORMATIONS[self.formation.get()] if mass else 'source'
            args = (count, mode, player)
            if formation != 'source':
                args += (formation, self._integer(self.formation_gap, '阵型间距', 32, 2048))
            self._mouse_submit('clone_selected', args, '大量复制' if mass else '复制单位', hotkey=hotkey)
        self._with_input(submit)

    def _clone_self(self, hotkey=False):
        # Ctrl+A always ignores the panel owner setting.
        self._mouse_submit('clone_selected', (1, 'self', 0), '复制给自己', hotkey=hotkey)

    def _replace(self):
        def submit():
            rawcode = self.replace_id.get().strip()
            if len(rawcode) != 4 or not rawcode.isascii() or not rawcode.isalnum():
                raise ValueError('单位ID必须是4位ASCII字母或数字，区分大小写')
            self._enqueue('replace_selected', (rawcode,), '替换单位')
        self._with_input(submit)

    def _integer(self, variable, label, minimum=0, maximum=100_000_000):
        try: value = int(variable.get().strip())
        except ValueError: raise ValueError(label+'必须填写整数') from None
        if not minimum <= value <= maximum: raise ValueError(f'{label}范围为 {minimum}～{maximum}')
        return value

    def _with_input(self, callback):
        try: callback()
        except ValueError as exc: messagebox.showerror('输入无效', str(exc), parent=self.root)

    def _player(self):
        if self.selected_slot is None: raise ValueError('请先读取并在玩家列表中选择一个玩家')
        return self.selected_slot

    def _set_resource(self, key):
        self._with_input(lambda: self._enqueue('set_resource', (self._player(), key, self._integer(self.resource_values[key], dict(RESOURCE_LABELS)[key])), '设置'+dict(RESOURCE_LABELS)[key]))

    def _add_resources(self):
        self._with_input(lambda: self._enqueue('add_resources', (self._player(), self._integer(self.add_amount, '增加数量', 1)), '增加金币木材'))

    def _hero_level(self):
        self._with_input(lambda: self._enqueue('set_hero_level', (self._integer(self.level, '英雄等级', 1, 1000) if self.custom_level.get() else 1, not self.custom_level.get()), '设置英雄等级' if self.custom_level.get() else '英雄等级增加1'))

    def _hero_stats(self):
        def submit():
            values = tuple(self._integer(v, name, 0, 100_000) for v, name in zip(self.stats, ('力量', '敏捷', '智力'))) if self.custom_stats.get() else (2, 2, 2)
            self._enqueue('set_hero_attributes', (*values, not self.custom_stats.get()), '设置永久三围' if self.custom_stats.get() else '永久三围各增加2')
        self._with_input(submit)

    def _set_busy(self, busy):
        self.busy = busy
        for button in self.buttons:
            disabled = self.closing or busy or (button in self.connected_buttons and not self.pid) or self.offline
            button.configure(state='disabled' if disabled else 'normal')

    def _enqueue(self, method, args, title):
        # Do not replay a hotkey or queue an old selection behind a slow action.
        if self.offline or self.closing or self.busy: return
        if method != 'connect' and not self.pid:
            self.status.set('请先连接 Legacy 游戏。'); return
        self._set_busy(True); self.status.set(title+'，请稍候…')
        self.jobs.put((method, args, title))

    def _worker(self):
        while True:
            method, args, title = self.jobs.get()
            try:
                if method == 'close':
                    try:
                        if self.backend is not None: self.backend.close()
                    except Exception:
                        pass  # A dead process must not keep the trainer window open.
                    self.results.put(('closed', None, title)); return
                from legacy_backend import LegacyTrainer, MouseLocationUnavailable
                if self.backend is None:
                    self.backend = LegacyTrainer(target_path=self.target_path)
                try:
                    data = getattr(self.backend, method)(*args)
                except MouseLocationUnavailable as exc:
                    self.results.put(('mouse_unavailable', str(exc), title))
                else:
                    self.results.put(('ok', data, title))
            except Exception as exc:
                self.results.put(('error', str(exc), title))

    @staticmethod
    def _number(value):
        try: return f'{float(value):g}'
        except (ValueError, TypeError): return '未确认'

    def _apply_snapshot(self, data):
        last_world = self.data.get('world')
        if last_world and data.get('world')!=last_world and self.classic_map:
            self._update_catalog()
        if not isinstance(data, dict): raise ValueError('后端没有返回有效的读取结果')
        new_pid = int(data.get('pid') or 0)
        if new_pid != self.pid: self.selected_slot = None
        self.data, self.pid = data, new_pid
        self.identity.set(f'PID {self.pid} · {data.get("profile", "Legacy 1.29.2")}')
        self.players.delete(*self.players.get_children())
        # Use the backend's verified map mode; slot numbers alone cannot tell
        # whether an old script's Player(12..15) aliases the neutral players.
        neutral_start = 12 if data.get('old_map_neutral_aliases', False) else 24
        neutrals = ('中立敌对', '中立受害者', '中立额外', '中立被动')
        previous_target = self.owner_choices.get(self.owner_player.get())
        self.owner_choices = {}
        for p in data.get('players', []):
            slot = int(p['slot'])
            label = f'{neutrals[slot-neutral_start]}（玩家{slot+1}）' if neutral_start <= slot < neutral_start+4 else f'玩家 {slot+1}'
            self.owner_choices[label] = slot
            self.players.insert('', 'end', iid=str(slot), values=(label, '是' if slot == data.get('local_player') else '', *(p.get(key, '未确认') for key, _ in RESOURCE_LABELS)))
        self.owner_combo.configure(values=list(self.owner_choices))
        active = {p['slot'] for p in data.get('players', []) if p.get('state')==1}
        self.classic_players = {label:slot for label,slot in self.owner_choices.items() if slot in active}
        self.classic_player_box.configure(values=tuple(self.classic_players))
        if self.classic_player.get() not in self.classic_players:
            self.classic_player.set(next((label for label,slot in self.classic_players.items()
                                          if slot==data.get('local_player')),next(iter(self.classic_players),'')))
        target = previous_target if previous_target in self.owner_choices.values() else data.get('local_player')
        self.owner_player.set(next((label for label, slot in self.owner_choices.items() if slot == target), next(iter(self.owner_choices), '')))
        self._update_owner_mode()
        available = self.players.get_children()
        if str(self.selected_slot) not in available:
            local = str(data.get('local_player', ''))
            self.selected_slot = int(local if local in available else available[0]) if available else None
        if self.selected_slot is not None:
            self.players.selection_set(str(self.selected_slot)); self._select_player()
        self.units.delete(*self.units.get_children())
        for index, unit in enumerate(data.get('units', [])):
            hero = unit.get('hero', False)
            life = self._number(unit.get('hp'))+' / '+self._number(unit.get('max_hp'))
            mana = self._number(unit.get('mp'))+' / '+self._number(unit.get('max_mp'))
            owner = unit.get('owner')
            self.units.insert('', 'end', iid=str(index), values=(unit.get('type_id', '未确认'), owner+1 if isinstance(owner, int) else '未确认', life, mana, *(unit.get(key, '未确认') if hero else '—' for key in ('level', 'str', 'agi', 'int'))))

    def _select_player(self, _event=None):
        chosen = self.players.selection()
        if not chosen: return
        self.selected_slot = int(chosen[0])
        player = next((p for p in self.data.get('players', []) if p['slot'] == self.selected_slot), None)
        if player:
            for key, _ in RESOURCE_LABELS: self.resource_values[key].set(str(player.get(key, '')))

    def _drain_results(self):
        try:
            while True:
                kind, value, title = self.results.get_nowait()
                if kind == 'closed': self.root.destroy(); return
                if self.closing: continue
                if kind == 'mouse_unavailable':
                    self.status.set(f'{title}已跳过。{value}')
                    self._set_busy(False)
                    continue
                if kind == 'ok':
                    try:
                        self._apply_snapshot(value)
                        if value.get('message'):
                            self.status.set(str(value['message']))
                        elif value.get('applied') == 0 and title not in ('连接', '读取'):
                            self.status.set('未发现符合条件的选中目标，未作修改')
                        else:
                            self.status.set(f'{title}完成；读取到 {len(value.get("players", []))} 个玩家槽位、{len(value.get("units", []))} 个选中单位。')
                    except Exception as exc: kind, value = 'error', str(exc)
                if kind == 'error':
                    if title in ('连接', '读取'):
                        self.pid = 0; self.identity.set('本次读取未确认，请重新连接')
                        self.players.delete(*self.players.get_children()); self.units.delete(*self.units.get_children())
                        self.owner_choices = {}; self.owner_player.set(''); self.owner_combo.configure(values=())
                        self._update_owner_mode()
                    self.status.set(title+'未完成：'+str(value))
                    messagebox.showerror('操作未完成', str(value), parent=self.root)
                self._set_busy(False)
        except queue.Empty: pass
        self.root.after(60, self._drain_results)

    def _make_hotkey_api(self):
        self.user32 = None
        if os.name != 'nt': return
        from ctypes import wintypes as w
        self.user32 = ctypes.WinDLL('user32', use_last_error=True)
        self.user32.GetForegroundWindow.restype = w.HWND
        self.user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
        self.user32.GetWindowThreadProcessId.restype = w.DWORD
        self.user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
        self.user32.GetAsyncKeyState.restype = ctypes.c_short

    def _poll_hotkeys(self):
        if self.closing: return
        pressed = set()
        released = set()
        foreground = False
        if self.user32 and self.pid and self.hotkeys.get() and not self.offline:
            from ctypes import wintypes as w
            front_pid = w.DWORD()
            self.user32.GetWindowThreadProcessId(self.user32.GetForegroundWindow(), ctypes.byref(front_pid))
            if front_pid.value == self.pid:
                foreground = True
                down = lambda key: bool(self.user32.GetAsyncKeyState(key) & 0x8000)
                ctrl, alt = down(0x11), down(0x12)
                shift = down(0x10)
                letters = sum(bit for vk, bit in REVIVE_PART_KEYS.items() if down(vk))
                revive_edges = 0
                if alt or shift or self.busy:
                    self.revive_shortcut.suspend(letters)
                else:
                    revive_edges = self.revive_shortcut.update(letters, ctrl)
                    if revive_edges & 4:
                        released.add('revive')
                if down(0x74) and not ctrl and not alt: pressed.add('read')
                if ctrl and not alt:
                    if down(0x20): pressed.add('fill')
                    if down(ord('Q')): pressed.add('level')
                    if down(ord('L')): pressed.add('resources')
                    if down(ord('B')): pressed.add('clone')
                    if down(ord('A')): pressed.add('clone_self')
                    if down(ord('N')): pressed.add('mass_clone')
                    if down(ord('X')): pressed.add('teleport')
                    if down(ord('U')) and down(ord('8')): pressed.add('replace')
                if alt and not ctrl and down(ord('Q')): pressed.add('stats')
                if not alt and not shift:
                    for index, (_, key_name, vk, _, _) in enumerate(ELEPHANT_ACTIONS):
                        if ctrl == key_name.startswith('Ctrl+') and down(vk): pressed.add(index)
                    for index, (_, _, vk, _, _) in enumerate(EXTENDED_ACTIONS, len(ELEPHANT_ACTIONS)):
                        part = REVIVE_PART_KEYS.get(vk)
                        if part:
                            if revive_edges & part: released.add(index)
                        elif ctrl and down(vk):
                            pressed.add(index)
        if not foreground:
            self.revive_shortcut.suspend()
        edges = (pressed - self.held) | released; self.held = pressed
        actions = {'read': lambda: self._enqueue('snapshot', (), '读取'), 'fill': lambda: self._enqueue('fill_selected', (), '补满生命魔法'), 'level': self._hero_level, 'stats': self._hero_stats, 'resources': self._add_resources,
            'clone': lambda: self._clone(False, True), 'clone_self': lambda: self._clone_self(True),
            'mass_clone': lambda: self._clone(True, True), 'replace': self._replace, 'teleport': lambda: self._teleport(True),
            'revive': lambda: self._classic_player_action('revive_player_heroes', '复活阵亡英雄', hotkey=True)}
        if not self.busy:
            for key in ('revive', 'replace', 'teleport', 'read', 'fill', 'level', 'stats', 'resources', 'clone_self', 'clone', 'mass_clone'):
                if key in edges: actions[key](); break
            else:
                for index, (label, _, _, method, args) in enumerate(ELEPHANT_ACTIONS):
                    if index in edges:
                        self._enqueue(method, args, label)
                        break
                else:
                    for index in range(len(EXTENDED_ACTIONS)):
                        if index+len(ELEPHANT_ACTIONS) in edges:
                            self._run_extended(index, True)
                            break
        self.root.after(60, self._poll_hotkeys)

    def close(self):
        if self.closing: return
        self.closing = True; self.hotkeys.set(False); self._set_busy(True)
        if self.offline: self.root.destroy(); return
        self.status.set('正在断开 Legacy 连接…'); self.jobs.put(('close', (), '关闭'))

    def ui_check(self, path):
        """Construct and inspect all tabs without importing/starting a backend."""
        self.root.update_idletasks()
        self.tabs.select(1); self.root.update_idletasks()
        default_disabled = self.level_entry.instate(['disabled']) and all(e.instate(['disabled']) for e in self.stat_entries)
        self.custom_level.set(True); self.custom_stats.set(True); self._update_custom()
        custom_enabled = not self.level_entry.instate(['disabled']) and all(not e.instate(['disabled']) for e in self.stat_entries)
        self.custom_level.set(False); self.custom_stats.set(False); self._update_custom()
        self.tabs.select(2); self.root.update_idletasks()
        clone_defaults = self.owner_mode.get() == 'self' and self.clone_count.get() == '10' and self.replace_id.get() == 'zhyd'
        formation_defaults = self.formation.get() == '全部落在鼠标点' and self.spacing.instate(['disabled'])
        self.tabs.select(3); self.root.update_idletasks()
        teleport_defaults = self.teleport_mode.get() == 'cursor' and all(e.instate(['disabled']) for e in self.coordinate_entries)
        self.teleport_mode.set('coords'); self._update_teleport()
        teleport_inputs = all(not e.instate(['disabled']) for e in self.coordinate_entries)
        self.teleport_mode.set('cursor'); self._update_teleport()
        army_defaults = self.army_scope.get() == '全部单位' and not self.include_buildings.get()
        self.root.geometry('800x620'); self.root.update()
        elephant_ready = len(self.elephant_buttons) == 7 and all(
            button.winfo_viewable() and button.instate(['disabled']) for button in self.elephant_buttons)
        elephant_fits = all(
            widget.winfo_rooty()+widget.winfo_height() <= self.tabs.winfo_rooty()+self.tabs.winfo_height()
            for widget in self.elephant_buttons + [self.elephant_last_control])
        self.tabs.select(4); self.root.update()
        extended_ready = len(self.extended_buttons) == 14 and all(
            button.winfo_viewable() and button.instate(['disabled']) for button in self.extended_buttons)
        extended_fits = all(
            widget.winfo_rooty()+widget.winfo_height() <= self.tabs.winfo_rooty()+self.tabs.winfo_height()
            and widget.winfo_rootx()+widget.winfo_width() <= self.tabs.winfo_rootx()+self.tabs.winfo_width()
            for widget in self.extended_buttons + [self.extended_help])
        self.tabs.select(5); self.root.update()
        classic_ready = len(self.classic_buttons)==10 and all(
            button.winfo_viewable() and button.instate(['disabled']) for button in self.classic_buttons)
        classic_fits = all(
            widget.winfo_rooty()+widget.winfo_height() <= self.tabs.winfo_rooty()+self.tabs.winfo_height()
            and widget.winfo_rootx()+widget.winfo_width() <= self.tabs.winfo_rootx()+self.tabs.winfo_width()
            for widget in self.classic_buttons + [self.classic_help])
        self.root.geometry('980x740'); self.root.update()
        report = dict(ok=self.offline and default_disabled and custom_enabled and clone_defaults and formation_defaults
                      and teleport_defaults and teleport_inputs and army_defaults and elephant_ready and elephant_fits
                      and extended_ready and extended_fits and classic_ready and classic_fits
                      and len(self.tabs.tabs()) == 6,
            offline=self.offline, backend_imported=self.backend is not None, tabs=[self.tabs.tab(t, 'text') for t in self.tabs.tabs()],
            buttons=len(self.buttons), hotkeys_default_off=not self.hotkeys.get(), custom_inputs_default_disabled=default_disabled,
            checkbox_enables_custom_inputs=custom_enabled, target_path=self.target_path,
            clone_defaults_valid=clone_defaults, clone_owner_options=['self', 'selected', 'player'], replace_id_default=self.replace_id.get(),
            formation_defaults_valid=formation_defaults, teleport_defaults_valid=teleport_defaults,
            teleport_coordinate_input_enabled=teleport_inputs, army_defaults_valid=army_defaults,
            elephant_buttons_at_minimum_size=elephant_fits,
            elephant_actions=[button.cget('text') for button in self.elephant_buttons],
            extended_buttons_at_minimum_size=extended_fits,
            extended_actions=[button.cget('text') for button in self.extended_buttons],
            classic_buttons_at_minimum_size=classic_fits,
            classic_actions=[button.cget('text') for button in self.classic_buttons],
            catalog_counts={kind:len(entries) for kind,entries in self.classic_catalog.items()},
            controls_constructed=True, game_process_attached=False, gameplay_mutations=False,
            width=self.root.winfo_width(), height=self.root.winfo_height())
        target = Path(path); target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        self.close()


def main():
    parser = argparse.ArgumentParser(description='Legacy 1.29.2 修改器 v0.3.1')
    parser.add_argument('--offline', action='store_true', help='仅显示界面，不导入后端或连接游戏')
    parser.add_argument('--ui-check', metavar='REPORT_JSON', help='离线检查界面控件并退出')
    parser.add_argument('--read-only-probe', metavar='REPORT_JSON', help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.ui_check and not args.offline: parser.error('--ui-check 必须同时使用 --offline')
    if args.read_only_probe:
        if args.offline or args.ui_check: parser.error('只读探测不能与离线检查同时使用')
        from legacy_backend import LegacyTrainer
        backend=LegacyTrainer()
        try:
            backend.connect()
            report=dict(ok=True,gameplay_mutations=False,snapshot=backend.clone_preview())
        except Exception as exc: report=dict(ok=False,gameplay_mutations=False,error=str(exc),details=vars(exc))
        finally: backend.close()
        target=Path(args.read_only_probe);target.parent.mkdir(parents=True,exist_ok=True)
        target.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
        return
    root = tk.Tk(); app = TrainerWindow(root, offline=args.offline)
    if args.ui_check: root.after(200, lambda: app.ui_check(args.ui_check))
    root.mainloop()


if __name__ == '__main__': main()
