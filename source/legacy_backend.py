"""Exact-build Legacy backend. No old Reforged address/ABI is imported.

The x86 host schedules requests on the selected game's own message thread.
All setters are explicit actions; connecting and snapshot() are read-only.
"""
from pathlib import Path
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import math
import mmap
import os
import queue
import secrets
import subprocess
import sys
import threading
import time

ROOT=Path(getattr(sys,'_MEIPASS',Path(__file__).resolve().parent))
TARGET=r'E:\Games\Warcraft III (Legacy)\Warcraft III.exe'
MAGIC=0x4c313239
PROTOCOL_VERSION=12
EXPLODE,MAP_REVEAL,INVULNERABILITY,RESET_COOLDOWN,DUPLICATE_ITEMS=15,16,17,18,19
(DROP_ITEMS,ADD_ITEM,ITEM_CHARGES,UNIT_SCALE,ADD_ABILITY,ABILITY_LEVEL,REMOVE_ABILITY,
 PLAYER_CONTROL,ALL_AURAS,ALL_PASSIVES,NO_DEFEAT,REINFORCEMENT,PRESET_ITEM,PRESET_TECH)=range(20,34)
(MAX_HERO_LEVEL,ADD_SKILL_POINT,DELETE_UNIT,GROUND_ITEM,UPGRADE_ABILITIES,ALL_TECH,
 FILL_PLAYER_RESOURCES,REVIVE_HEROES)=range(34,42)
MAX_TECH_CODES=1024
PACKET_BYTES=11416
MOUSE_ACTIONS=(6,14,REINFORCEMENT,GROUND_ITEM,REVIVE_HEROES)
MOUSE_UNAVAILABLE=132
MOUSE_INPUT_PENDING=133
MOUSE_SAMPLE_STAGE=1324
MOUSE_ATTEMPTS=4
MOUSE_RETRY_INTERVAL=0.02
class PlayerRow(C.Structure):
    _fields_=[('slot',C.c_uint32),('handle',C.c_uint32),('state',C.c_uint32),('gold',C.c_int32),('lumber',C.c_int32),('food_used',C.c_int32),('food_cap',C.c_int32)]
class UnitRow(C.Structure):
    _fields_=[(n,C.c_uint32) for n in ('handle','type','owner','hero')]+[(n,C.c_int32) for n in ('level','strength','agility','intelligence')]+[(n,C.c_float) for n in ('hp','max_hp','mp','max_mp')]
class AbilityRow(C.Structure):
    _fields_=[(n,C.c_uint32) for n in ('rawcode','level','flags')]
class ItemRow(C.Structure):
    _fields_=[('handle',C.c_uint32),('type',C.c_uint32),('charges',C.c_int32),('life',C.c_float),('invulnerable',C.c_uint32),('pawnable',C.c_uint32)]
class UnitSpec(C.Structure):
    _fields_=[('base',UnitRow)]+[(n,C.c_float) for n in ('x','y','facing')]+[(n,C.c_uint32) for n in ('xp','points','paused','xp_paused','ability_count','item_nodes')]+[('abilities',AbilityRow*128),('items',ItemRow*6)]
class Packet(C.Structure):
    _pack_=4
    _fields_=[(n,C.c_uint32) for n in ('magic','version','bytes','pid','nonce','seq','ack','status','error','action','target','kind')]+[(n,C.c_int32) for n in ('a','b','c','delta')]+[(n,C.c_uint32) for n in ('expected_world','expected_player','expected_count')]+[(n,C.c_uint32*64) for n in ('expected_units','expected_types','expected_owners')]+[(n,C.c_uint32) for n in ('world','module_base','local_player','player_count','unit_count','applied','stage')]+[('players',PlayerRow*28),('units',UnitRow*64),('detail',UnitSpec),('created_count',C.c_uint32),('created',C.c_uint32*200),('warnings',C.c_uint32)]+[(n,C.c_float) for n in ('requested_x','requested_y','actual_x','actual_y')]+[('tech_count',C.c_uint32),('tech_codes',C.c_uint32*MAX_TECH_CODES)]

K=C.WinDLL('kernel32',use_last_error=True);U=C.WinDLL('user32',use_last_error=True);PS=C.WinDLL('psapi',use_last_error=True)
K.OpenProcess.argtypes=[W.DWORD,W.BOOL,W.DWORD];K.OpenProcess.restype=W.HANDLE
K.CloseHandle.argtypes=[W.HANDLE];K.CloseHandle.restype=W.BOOL
K.QueryFullProcessImageNameW.argtypes=[W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD)];K.QueryFullProcessImageNameW.restype=W.BOOL
K.GetProcessTimes.argtypes=[W.HANDLE,C.POINTER(W.FILETIME),C.POINTER(W.FILETIME),C.POINTER(W.FILETIME),C.POINTER(W.FILETIME)];K.GetProcessTimes.restype=W.BOOL
PS.EnumProcesses.argtypes=[C.c_void_p,W.DWORD,C.POINTER(W.DWORD)];PS.EnumProcesses.restype=W.BOOL
U.GetWindowThreadProcessId.argtypes=[W.HWND,C.POINTER(W.DWORD)];U.GetWindowThreadProcessId.restype=W.DWORD
U.IsWindowVisible.argtypes=[W.HWND];U.IsWindowVisible.restype=W.BOOL
U.GetClientRect.argtypes=[W.HWND,C.POINTER(W.RECT)];U.GetClientRect.restype=W.BOOL
U.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM];U.PostMessageW.restype=W.BOOL
U.RegisterWindowMessageW.argtypes=[W.LPCWSTR];U.RegisterWindowMessageW.restype=W.UINT
ENUM=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
U.EnumWindows.argtypes=[ENUM,W.LPARAM];U.EnumWindows.restype=W.BOOL

def process_identity(pid):
    h=K.OpenProcess(0x1000,False,pid)
    if not h:raise RuntimeError('无法读取游戏进程；请以与游戏相同的权限运行修改器。')
    try:
        text=C.create_unicode_buffer(32768);size=W.DWORD(len(text))
        if not K.QueryFullProcessImageNameW(h,0,text,C.byref(size)):raise C.WinError(C.get_last_error())
        created,exited,kernel,user=(W.FILETIME() for _ in range(4))
        if not K.GetProcessTimes(h,C.byref(created),C.byref(exited),C.byref(kernel),C.byref(user)):raise C.WinError(C.get_last_error())
        return os.path.normcase(os.path.abspath(text.value)),(created.dwHighDateTime<<32)|created.dwLowDateTime
    finally:K.CloseHandle(h)

def find_target(path):
    values=(W.DWORD*8192)();size=W.DWORD();wanted=os.path.normcase(os.path.abspath(path));matches=[]
    if not PS.EnumProcesses(values,C.sizeof(values),C.byref(size)):raise C.WinError(C.get_last_error())
    for pid in values[:size.value//4]:
        if not pid:continue
        try:
            identity=process_identity(pid)
            if identity[0]==wanted:matches.append((pid,identity))
        except (OSError,RuntimeError):continue
    if len(matches)!=1:raise RuntimeError('请先从指定 Legacy 目录启动游戏并进入地图；同一路径只能运行一个游戏进程。')
    pid,identity=matches[0];windows=[]
    @ENUM
    def visitor(hwnd,unused):
        owner=W.DWORD();U.GetWindowThreadProcessId(hwnd,C.byref(owner))
        if owner.value==pid and U.IsWindowVisible(hwnd):
            rect=W.RECT()
            if U.GetClientRect(hwnd,C.byref(rect)):windows.append(((rect.right-rect.left)*(rect.bottom-rect.top),int(hwnd)))
        return True
    U.EnumWindows(visitor,0)
    if not windows:raise RuntimeError('没有找到 Legacy 游戏窗口。')
    return pid,max(windows)[1],identity

ERRORS={103:'当前游戏接口与已核对的1.29.2版本不同。',104:'地图或脚本环境尚未就绪，请进入地图并选中单位后重新读取。',105:'地图、目标玩家或选中单位已经变化，请重新读取后再操作。',106:'参数超出允许范围。',108:'此前调用发生异常，本次连接已停用，请断开后核对游戏状态。',109:'游戏接口读回值未完全符合设置值，请先读取核对。',110:'该普通玩家槽位未在当前地图启用。',111:'选择单位超过64个，无法核对完整列表。'}

ERRORS.update({120:'单位、技能或物品快照超出本版支持范围。',121:'未能创建目标单位，请核对单位ID是否存在。',122:'创建或替换期间单位身份发生变化，已停止。',123:'部分技能未能复制到目标单位。',124:'背包或物品读回不符，已停止；请核对原单位与新单位。',125:'英雄或生命魔法状态未能完整复制。',126:'本版不复制或替换已死亡单位。'})
ERRORS.update({
    127:'请选择至少一个单位；全军操作要求所选单位属于同一玩家。',
    128:'无法核对目标坐标，请把游戏视角移到地图内后重试。',
    129:'引擎未确认精确落点。可能遇到建筑落点限制、地形或地图触发器。',
    130:'玩家单位数量或冻结记录超过 2048，已停止。',
    131:'方阵、圆环、直线和分散阵型要求只选一个源单位，间距为 32～2048。',
    MOUSE_UNAVAILABLE:'请在游戏窗口内指向地图地面。',
    MOUSE_INPUT_PENDING:'游戏尚未更新鼠标落点，请在目标地面稍停再按一次。',
    134:'引擎返回的建筑位置离目标过远。请将鼠标指向空旷地面后重试。',
    135:'建筑落点有偏差，且无法确认已经移回。请读取当前状态并核对建筑位置。',
    136:'未能核对物品副本或原背包内容，请查看背包和单位脚边地面。',
    138:'引擎回读的无敌状态未达到要求。该单位可能有额外的地图保护效果。',
    139:'技能不存在、无法移除或该地图不支持所填技能等级。',
    140:'当前地图未接受单人模式的防止失败指令。',
    141:'未读到该科技达到 1 级，请核对科技 ID 是否存在于当前地图。',
    142:'引擎仍能解析目标单位，未能确认删除结果。',
    143:'未能读取地图英雄等级上限，或英雄升级结果与上限不符。',
    144:'未能确认英雄技能点增加了 1。',
    145:'未能核对落地物品，请检查物品 ID 或目标地面。',
    146:'游戏回读的科技等级与目标不符。',
    147:'引擎未确认该英雄已经复活，请查看地图中的英雄状态。',
})

class MouseLocationUnavailable(RuntimeError):
    def __init__(self, reply):
        super().__init__(ERRORS[reply.error])
        self.reply=reply
        self.stage=reply.stage
        self.retryable=reply.error==MOUSE_INPUT_PENDING and reply.stage==MOUSE_SAMPLE_STAGE and not reply.applied

class LegacyTrainer:
    def __init__(self,target_path=TARGET):
        self.target_path=str(target_path);self.pid=0;self.hwnd=0;self.identity=None
        self.host=None;self.mapping=None;self.last=None;self.sequence=0;self.poisoned=False;self.needs_read=False;self.lock=threading.RLock()
        self.profile=json.loads((ROOT/'profile.json').read_text('utf8'));self.native_dir=ROOT/'legacy32'
        if C.sizeof(Packet)!=PACKET_BYTES:raise RuntimeError('修改器协议结构大小不符。')
    def connect(self):
        with self.lock:
            self.close()
            if hashlib.sha256(Path(self.target_path).read_bytes()).hexdigest()!=self.profile['sha256']:raise RuntimeError('游戏EXE不是已适配的1.29.2.9231；拒绝使用旧地址。')
            self.pid,self.hwnd,self.identity=find_target(self.target_path)
            self.nonce=secrets.randbits(32) or 1
            self.mapping=mmap.mmap(-1,C.sizeof(Packet),tagname=f'Local\\War3Legacy129-V12-{self.pid}-{self.nonce:08x}')
            self.message=U.RegisterWindowMessageW('War3Legacy129.BasicTrainer.v12')
            # Keep x86 files in their own directory. A frozen x64 Python UCRT
            # beside a 32-bit EXE would otherwise be picked up by its loader.
            self.host=subprocess.Popen([str(self.native_dir/'legacy_host32_v12.exe'),str(self.pid),str(self.hwnd)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
            startup=queue.Queue();stream=self.host.stdout
            threading.Thread(target=lambda:startup.put(stream.readline()),daemon=True).start()
            try:line=startup.get(timeout=5).decode('ascii','replace').strip()
            except queue.Empty:self.close();raise RuntimeError('32位连接助手启动超时；本次没有发送游戏操作。')
            if not line.startswith('READY '):
                code=self.host.poll();self.close();raise RuntimeError(f'32位连接助手未启动（返回 {code}），请确认没有另一份Legacy修改器占用连接。')
            try:return self.snapshot()
            except Exception:self.close();raise
    def _request(self,action=0,**args):
        with self.lock:
            if not self.mapping or not self.host or self.host.poll() is not None:raise RuntimeError('尚未连接Legacy游戏。')
            if self.poisoned:raise RuntimeError('上次请求状态不确定，请先断开并核对游戏；本次不会重放操作。')
            if action and self.needs_read:raise RuntimeError('上次操作可能部分生效，请先按F5或点击读取核对，暂不继续修改。')
            if process_identity(self.pid)!=self.identity:raise RuntimeError('游戏进程已更换，请重新连接。')
            p=Packet();p.magic=MAGIC;p.version=PROTOCOL_VERSION;p.bytes=C.sizeof(p);p.pid=self.pid;p.nonce=self.nonce
            self.sequence=(self.sequence+1)&0x7fffffff or 1;p.seq=self.sequence;p.status=1;p.action=action
            for key,value in args.items():setattr(p,key,value)
            if action:
                if self.last is None:raise RuntimeError('请先读取当前地图。')
                p.expected_world=self.last.world
                for row in self.last.players[:self.last.player_count]:
                    if row.slot==p.target:p.expected_player=row.handle;break
                p.expected_count=self.last.unit_count
                for i in range(p.expected_count):
                    unit=self.last.units[i];p.expected_units[i]=unit.handle;p.expected_types[i]=unit.type;p.expected_owners[i]=unit.owner
            self.mapping.seek(0);self.mapping.write(bytes(p))
            if not U.PostMessageW(self.hwnd,self.message,self.nonce,0):raise C.WinError(C.get_last_error())
            deadline=time.monotonic()+5
            while time.monotonic()<deadline:
                result=Packet.from_buffer_copy(self.mapping[:])
                if result.ack==p.seq:
                    if result.magic!=MAGIC or result.version!=p.version or result.nonce!=self.nonce or result.pid!=self.pid or result.bytes!=C.sizeof(p):self.poisoned=True;raise RuntimeError('连接响应身份不符。')
                    if result.status!=3 or result.error:
                        mouse_action=action in MOUSE_ACTIONS or (action==10 and not p.kind)
                        if mouse_action and not result.applied and result.error in (MOUSE_UNAVAILABLE,MOUSE_INPUT_PENDING):
                            exc=MouseLocationUnavailable(result)
                            if not exc.retryable:self._log_error(result)
                            raise exc
                        if result.error>=0x80000000:self.poisoned=True
                        message=ERRORS.get(result.error,f'32位接口异常 0x{result.error:08X}。')
                        if action and result.applied:
                            self.needs_read=True
                            message+=f' 已尝试操作 {result.applied} 个目标，部分修改可能已生效。不要重复执行，请先按F5读取核对。'
                        exc=RuntimeError(message)
                        exc.stage=result.stage;exc.world=result.world;exc.local_player=result.local_player;exc.player_count=result.player_count
                        self._log_error(result)
                        raise exc
                    if not 0<result.player_count<=28 or result.unit_count>64 or result.created_count>200 or result.detail.ability_count>128:self.poisoned=True;raise RuntimeError('游戏列表数量无效。')
                    self.last=result
                    if not action:self.needs_read=False
                    return self._data(result)
                if self.host.poll() is not None:raise RuntimeError('32位连接助手已退出。')
                time.sleep(.01)
            self.poisoned=True;raise RuntimeError('游戏未在5秒内确认请求；不自动重试，请先核对游戏状态后重新连接。')
    def _log_error(self,result):
        try:
            folder=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'War3LegacyTrainer'
            folder.mkdir(parents=True,exist_ok=True)
            report={k:int(getattr(result,k)) for k in ('pid','seq','action','error','stage','applied','world','player_count','unit_count')}
            report.update(profile=self.profile['version'],time=time.strftime('%Y-%m-%d %H:%M:%S'))
            (folder/'last-error.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),'utf8')
        except OSError:pass
    def _data(self,p):
        rows=[]
        for r in p.units[:p.unit_count]:
            rows.append(dict(handle=r.handle,type_id=r.type.to_bytes(4,'big').decode('ascii','replace'),owner=r.owner,hero=bool(r.hero),hp=round(r.hp,2),max_hp=round(r.max_hp,2),mp=round(r.mp,2),max_mp=round(r.max_mp,2),level=r.level,str=r.strength,agi=r.agility,int=r.intelligence))
        result=dict(pid=self.pid,profile='Legacy '+self.profile['version'],local_player=p.local_player,world=p.world,applied=p.applied,
            players=[dict(slot=r.slot,state=r.state,gold=r.gold,lumber=r.lumber,food_used=r.food_used,food_cap=r.food_cap) for r in p.players[:p.player_count]],units=rows,
            old_map_neutral_aliases=p.player_count==24)
        result['created']=list(p.created[:p.created_count]);result['warnings']=p.warnings
        if p.detail.base.handle:
            s=p.detail
            result['detail']=dict(handle=s.base.handle,type_id=s.base.type.to_bytes(4,'big').decode('ascii','replace'),x=s.x,y=s.y,facing=s.facing,xp=s.xp,points=s.points,paused=bool(s.paused),xp_paused=bool(s.xp_paused),item_nodes=s.item_nodes,
                abilities=[dict(id=a.rawcode.to_bytes(4,'big').decode('ascii','replace'),level=a.level,flags=a.flags) for a in s.abilities[:s.ability_count]],
                items=[dict(slot=i,handle=a.handle,id=a.type.to_bytes(4,'big').decode('ascii','replace'),charges=a.charges,life=a.life,invulnerable=bool(a.invulnerable),pawnable=bool(a.pawnable)) for i,a in enumerate(s.items) if a.handle])
        if p.action in (6,7):
            result['message']=f'已复制 {p.applied} 个单位。' if p.action==6 else f'已替换 {p.applied} 个单位。'
            if p.warnings&1:result['message']+=' 最大生命/魔法按本版整数接口取整。'
            if p.warnings&2:result['message']+=' 目标不是英雄，英雄等级/经验/三围/技能点不适用。'
        if p.action==10:
            result['message']=f'已瞬间移动 {p.applied} 个单位。' if p.applied else '没有符合条件且需要移动的选中单位。'
            if p.warnings&16:
                if p.applied:result['message']+=' 建筑落点按游戏占地网格对齐。'
                else:result['message']='目标位于建筑当前的占地网格。'
        if p.action in (6,10,14):
            result['target_point']=[p.requested_x,p.requested_y]
            if p.applied:
                result['first_actual_point']=[p.actual_x,p.actual_y]
                result['message']+=f' 首个单位实际落点 ({p.actual_x:.2f}, {p.actual_y:.2f})。'
        if p.action in (11,12,13):
            verb={11:'补满',12:'冻结',13:'恢复'}[p.action]
            result['message']=f'已{verb} {p.applied} 个单位。'
            if p.warnings&8:result['message']+=' 跳过已失效或归属已改变的冻结记录。'
        if p.action==EXPLODE:
            result['message']=f'已使 {p.applied} 个选中单位爆炸死亡。' if p.applied else '请先选中一个存活单位。'
        if p.action==MAP_REVEAL:
            result['message']='已开图。战争迷雾和黑幕均已关闭。' if p.kind else '已关图。战争迷雾和黑幕均已恢复。'
        if p.action==INVULNERABILITY:
            if p.kind:
                result['message']=f'已将 {p.applied} 个选中单位的护甲状态设为无敌。' if p.applied else '选中单位已无敌，或没有符合条件的存活单位。'
            else:
                result['message']=f'已解除 {p.applied} 个选中单位的无敌。' if p.applied else '没有需要解除无敌的存活选中单位。'
        if p.action==RESET_COOLDOWN:
            result['message']=f'已对 {p.applied} 个选中单位执行技能冷却重置。' if p.applied else '请先选中一个存活单位。'
        if p.action==DUPLICATE_ITEMS:
            result['message']=f'已复制 {p.applied} 件物品。请查看背包或单位脚边地面。' if p.applied else '选中单位的背包里没有可复制的物品。'
        if p.action==DROP_ITEMS:
            result['message']=f'已丢弃 {p.applied} 件背包物品。'
        if p.action in (ADD_ITEM,PRESET_ITEM):
            result['message']=f'已添加 {p.applied} 件物品。入包 {p.applied-p.warnings} 件，落地 {p.warnings} 件。'
        if p.action==ITEM_CHARGES:
            result['message']=f'已设置 {p.applied} 件物品的使用次数。'
        if p.action==UNIT_SCALE:
            result['message']=f'已为 {p.applied} 个单位发送大小设置。'
        if p.action in (ADD_ABILITY,ABILITY_LEVEL,REMOVE_ABILITY):
            verb={ADD_ABILITY:'添加技能',ABILITY_LEVEL:'设置技能等级',REMOVE_ABILITY:'移除技能'}[p.action]
            result['message']=f'{verb}已修改 {p.applied} 个单位。'
        if p.action==PLAYER_CONTROL:
            restored=p.warnings&0xff
            granted=p.applied-restored
            messages=[]
            if granted:messages.append(f'已获得 {granted} 名玩家的共享控制权。')
            if restored:messages.append(f'丧失对方控制权。已恢复 {restored} 名玩家的原有共享权限。')
            if p.warnings&0x100:messages.append('游戏内提示当前不可用。')
            result['message']=' '.join(messages) or '请选择要切换控制权的玩家单位。已有的共享权限保持原样。'
        if p.action in (ALL_AURAS,ALL_PASSIVES):
            label='全光环' if p.action==ALL_AURAS else '全被动'
            result['message']=f'{label}修改 {p.applied} 项。游戏未确认 {p.warnings} 项。'
        if p.action==NO_DEFEAT:
            result['message']='防止失败已开启。'
        if p.action==REINFORCEMENT:
            result['message']=f'已呼叫增援。实际落点 ({p.actual_x:.2f}, {p.actual_y:.2f})。'
        if p.action==PRESET_TECH:
            result['message']=f'本地玩家科技已确认达到 {int(p.actual_x)} 级。'
        if p.action==MAX_HERO_LEVEL:
            result['message']=f'已将 {p.applied} 名选中英雄升至地图最高等级 {int(p.actual_x)}。'
        if p.action==ADD_SKILL_POINT:
            result['message']=f'已为 {p.applied} 名选中英雄各增加 1 点技能点。'
        if p.action==DELETE_UNIT:
            result['message']=f'已移除 {p.applied} 个选中单位。'
        if p.action==GROUND_ITEM:
            result['message']=f'已创建地面物品。实际落点 ({p.actual_x:.2f}, {p.actual_y:.2f})。'
        if p.action==UPGRADE_ABILITIES:
            result['message']=f'已将 {p.applied} 项技能各升 1 级。{p.warnings} 项等级未变化。'
        if p.action==ALL_TECH:
            result['message']=f'已将 {p.applied} 项科技升至地图和玩家允许的最高等级。'
            if p.warnings:result['message']+=f' {p.warnings} 项在当前地图不可用。'
        if p.action==FILL_PLAYER_RESOURCES:
            result['message']=f'已补足 {p.applied} 项资源。金币和木材目标为 100 万，食物上限按地图上限。'
        if p.action==REVIVE_HEROES:
            if p.applied:
                result['message']=f'已在鼠标位置复活 {p.applied} 名阵亡英雄。实际落点 ({p.actual_x:.2f}, {p.actual_y:.2f})。'
            else:
                result['message']='该玩家当前没有可复活的阵亡英雄。'
        return result
    @staticmethod
    def _integer(value,low,high):
        if type(value) is not int or not low<=value<=high:raise ValueError(f'请输入 {low}～{high} 之间的整数。')
        return value
    def snapshot(self):return self._request()
    def set_resource(self,player,kind,value):
        kinds=dict(gold=1,lumber=2,food_used=5,food_cap=4)
        if kind not in kinds:raise ValueError('资源类型无效。')
        return self._request(1,target=self._integer(player,0,27),kind=kinds[kind],a=self._integer(value,0,100000000))
    def add_resources(self,player,amount):return self._request(2,target=self._integer(player,0,27),a=self._integer(amount,0,100000000))
    def _mouse_request(self,action,**args):
        # The bridge reports pending input before any mutation. Keep the same
        # selection snapshot so a new target cannot become eligible during a retry.
        for attempt in range(MOUSE_ATTEMPTS):
            try:return self._request(action,**args)
            except MouseLocationUnavailable as exc:
                if not exc.retryable:raise
                if attempt==MOUSE_ATTEMPTS-1:
                    self._log_error(exc.reply)
                    raise
                time.sleep(MOUSE_RETRY_INTERVAL)
    def _selected_action(self,action,**args):
        # Hotkeys mean the current selection, not the previous UI snapshot.
        # Acquire a fresh read, then require that exact selection at execution.
        with self.lock:
            if self.needs_read:raise RuntimeError('上次操作可能部分生效，请先按F5或点击读取核对，暂不继续修改。')
            self._request()
            if action in MOUSE_ACTIONS or (action==10 and not args.get('kind')):
                return self._mouse_request(action,**args)
            return self._request(action,**args)
    def fill_selected(self):return self._selected_action(3)
    def set_hero_level(self,value,delta=False):
        if type(delta) is not bool:raise ValueError('等级模式无效。')
        return self._selected_action(4,a=self._integer(value,1,1000),delta=int(delta))
    def set_hero_attributes(self,strength,agility,intelligence,delta=False):
        if type(delta) is not bool:raise ValueError('属性模式无效。')
        return self._selected_action(5,a=self._integer(strength,0,100000),b=self._integer(agility,0,100000),c=self._integer(intelligence,0,100000),delta=int(delta))
    def clone_selected(self,count=1,owner_mode='self',player=0,formation='source',gap=128):
        modes=dict(self=0,selected=1,player=2)
        formations=dict(source=0,square=1,ring=2,line=3,scatter=4)
        if owner_mode not in modes:raise ValueError('复制归属无效。')
        if formation not in formations:raise ValueError('复制阵型无效。')
        args=dict(a=self._integer(count,1,200),kind=modes[owner_mode],target=self._integer(player,0,27))
        if formation!='source':args.update(b=formations[formation],c=self._integer(gap,32,2048))
        return self._selected_action(6,**args)
    def replace_selected(self,rawcode='zhyd'):
        if type(rawcode) is not str or len(rawcode)!=4 or not rawcode.isascii() or not rawcode.isalnum():raise ValueError('请输入4位ASCII字母或数字单位ID。')
        return self._selected_action(7,b=int.from_bytes(rawcode.encode('ascii'),'big'))
    def clone_preview(self):return self._selected_action(8)
    def mouse_probe(self):return self._mouse_request(14)
    def teleport_selected(self,x=None,y=None):
        if x is None and y is None:return self._selected_action(10)
        return self._selected_action(10,kind=1,a=self._integer(x,-32768,32768),b=self._integer(y,-32768,32768))
    @staticmethod
    def _army_scope(scope):
        scopes=dict(all=0,heroes=1,nonheroes=2)
        if scope not in scopes:raise ValueError('全军范围无效。')
        return scopes[scope]
    def fill_army(self,scope='all'):
        return self._selected_action(11,kind=self._army_scope(scope))
    def freeze_army(self,scope='all',include_buildings=False):
        if type(include_buildings) is not bool:raise ValueError('建筑选项无效。')
        return self._selected_action(12,kind=self._army_scope(scope),a=int(include_buildings))
    def restore_army(self):return self._selected_action(13)
    def explode_selected(self):return self._selected_action(EXPLODE)
    def set_map_revealed(self,revealed):
        if type(revealed) is not bool:raise ValueError('开图状态无效。')
        return self._selected_action(MAP_REVEAL,kind=int(revealed))
    def set_selected_invulnerable(self,enabled):
        if type(enabled) is not bool:raise ValueError('无敌状态无效。')
        return self._selected_action(INVULNERABILITY,kind=int(enabled))
    def reset_selected_cooldown(self):return self._selected_action(RESET_COOLDOWN)
    def duplicate_selected_inventory(self):return self._selected_action(DUPLICATE_ITEMS)
    @staticmethod
    def _rawcode(text):
        if type(text) is not str or len(text)!=4 or not text.isascii() or not text.isalnum():
            raise ValueError('请输入区分大小写的 4 位 ASCII 字母或数字 ID。')
        return int.from_bytes(text.encode('ascii'),'big')
    def drop_selected_inventory(self):return self._selected_action(DROP_ITEMS)
    def add_selected_item(self,rawcode):return self._selected_action(ADD_ITEM,a=self._rawcode(rawcode))
    def set_selected_item_charges(self,count):
        return self._selected_action(ITEM_CHARGES,b=self._integer(count,1,1_000_000_000))
    def set_selected_scale(self,value):
        try:
            scale=float(value)
        except (ValueError,TypeError,OverflowError):
            raise ValueError('请输入 0.01～10 之间的大小倍率。') from None
        if type(value) is bool or not math.isfinite(scale) or not .01<=scale<=10:
            raise ValueError('请输入 0.01～10 之间的大小倍率。')
        return self._selected_action(UNIT_SCALE,b=round(scale*1000))
    def add_selected_ability(self,rawcode):return self._selected_action(ADD_ABILITY,a=self._rawcode(rawcode))
    def set_selected_ability_level(self,rawcode,level):
        return self._selected_action(ABILITY_LEVEL,a=self._rawcode(rawcode),b=self._integer(level,1,255))
    def remove_selected_ability(self,rawcode):return self._selected_action(REMOVE_ABILITY,a=self._rawcode(rawcode))
    def toggle_selected_player_control(self):return self._selected_action(PLAYER_CONTROL)
    def add_standard_auras(self):return self._selected_action(ALL_AURAS)
    def add_standard_passives(self):return self._selected_action(ALL_PASSIVES)
    def enable_no_defeat(self):return self._selected_action(NO_DEFEAT)
    def call_reinforcement(self,rawcode):return self._selected_action(REINFORCEMENT,a=self._rawcode(rawcode))
    def grant_preset_item(self,rawcode):return self._selected_action(PRESET_ITEM,a=self._rawcode(rawcode))
    def grant_preset_tech(self,rawcode):return self._selected_action(PRESET_TECH,a=self._rawcode(rawcode))
    def max_selected_hero_level(self):return self._selected_action(MAX_HERO_LEVEL)
    def add_selected_skill_point(self):return self._selected_action(ADD_SKILL_POINT)
    def delete_selected_units(self):return self._selected_action(DELETE_UNIT)
    def create_ground_item(self,rawcode):return self._selected_action(GROUND_ITEM,a=self._rawcode(rawcode))
    def upgrade_selected_abilities(self):return self._selected_action(UPGRADE_ABILITIES)
    def max_player_tech(self,player,rawcodes):
        codes=tuple(dict.fromkeys(self._rawcode(code) for code in rawcodes))
        if not 1<=len(codes)<=MAX_TECH_CODES:
            raise ValueError('请加载包含 1～1024 条科技的游戏资料。')
        return self._selected_action(ALL_TECH,target=self._integer(player,0,27),
            tech_count=len(codes),tech_codes=(C.c_uint32*MAX_TECH_CODES)(*codes))
    def fill_player_resources(self,player):
        return self._selected_action(FILL_PLAYER_RESOURCES,target=self._integer(player,0,27))
    def revive_player_heroes(self,player):
        return self._selected_action(REVIVE_HEROES,target=self._integer(player,0,27))
    def close(self):
        with self.lock:
            if self.host:
                try:
                    if self.host.poll() is None:
                        self.host.stdin.write(b'Q');self.host.stdin.flush();self.host.wait(timeout=3)
                except (OSError,subprocess.TimeoutExpired):
                    if self.host.poll() is None:self.host.terminate();self.host.wait(timeout=3)
                finally:
                    for stream in (self.host.stdin,self.host.stdout,self.host.stderr):
                        if stream:stream.close()
                self.host=None
            if self.mapping:self.mapping.close();self.mapping=None
            self.last=None;self.pid=0;self.hwnd=0;self.identity=None;self.poisoned=False;self.needs_read=False
