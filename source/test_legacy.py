"""No game access. Contract and caller-side validation tests."""
import ctypes as C
import json
import queue
import struct
import unittest
from pathlib import Path
from unittest.mock import Mock, call, patch
from legacy_backend import (MAX_TECH_CODES,PACKET_BYTES,Packet,LegacyTrainer,PlayerRow,UnitRow,UnitSpec,ItemRow,AbilityRow,
                            MouseLocationUnavailable,MOUSE_ATTEMPTS)
from legacy_catalog import _codes,_map_objects,_names,choice_code,display_choices
from ui import EXTENDED_ACTIONS,ReviveShortcut,TrainerWindow

class Contracts(unittest.TestCase):
    def test_structures(self):
        self.assertEqual(C.sizeof(Packet),PACKET_BYTES)
        self.assertEqual(Packet.tech_count.offset,7316)
        self.assertEqual(C.sizeof(PlayerRow),28);self.assertEqual(C.sizeof(UnitRow),48)
        self.assertEqual(C.sizeof(UnitSpec),1764);self.assertEqual(C.sizeof(ItemRow),24);self.assertEqual(C.sizeof(AbilityRow),12)
    def test_native_signatures(self):
        data=json.loads(Path('profile.json').read_text('utf8'))['natives']
        for name,signature in dict(GetUnitState='(Hunit;Hunitstate;)R',SetUnitState='(Hunit;Hunitstate;R)V',SetHeroStr='(Hunit;IB)V',SetHeroLevel='(Hunit;IB)V',GroupRemoveUnit='(Hgroup;Hunit;)V').items():
            self.assertEqual(data[name]['signature'],signature)
        for spec in data.values():
            self.assertEqual(len(bytes.fromhex(spec['code'])),36)
            self.assertTrue(all(0<=offset<32 for offset in spec['relocations']))
    def test_validation_stops_before_transport(self):
        t=LegacyTrainer();called=[];t._request=lambda *a,**kw:called.append((a,kw))
        for fn,args in [(t.set_resource,(0,'foo',1)),(t.set_resource,(28,'gold',1)),(t.set_resource,(0,'gold',100000001)),(t.set_hero_level,(1001,)),(t.set_hero_level,(True,)),(t.set_hero_attributes,(-1,2,3)),(t.set_hero_attributes,(2,3,100001))]:
            with self.subTest(args=args):
                with self.assertRaises(ValueError):fn(*args)
        self.assertEqual(called,[])
    def test_default_custom_modes_are_explicit(self):
        t=LegacyTrainer();calls=[];t._request=lambda *a,**kw:calls.append((a,kw))
        t.set_hero_level(1,True);t.set_hero_attributes(2,2,2,True);t.set_hero_level(10,False)
        self.assertEqual(calls[0],((),{}))
        self.assertEqual(calls[1],((4,),dict(a=1,delta=1)))
        self.assertEqual(calls[2],((),{}))
        self.assertEqual(calls[3],((5,),dict(a=2,b=2,c=2,delta=1)))
        self.assertEqual(calls[4],((),{}))
        self.assertEqual(calls[5],((4,),dict(a=10,delta=0)))
    def test_close_unconnected_is_safe(self):
        t=LegacyTrainer();t.close();t.close();self.assertIsNone(t.mapping)
    def test_partial_operation_cannot_be_implicitly_replayed(self):
        t=LegacyTrainer();t.needs_read=True;calls=[];t._request=lambda *a,**kw:calls.append((a,kw))
        with self.assertRaises(RuntimeError):t.set_hero_level(1,True)
        with self.assertRaises(RuntimeError):t.fill_selected()
        self.assertEqual(calls,[])
    def test_clone_modes_and_fresh_selection(self):
        t=LegacyTrainer();calls=[];t._request=lambda *a,**kw:calls.append((a,kw))
        for mode,value in [('self',0),('selected',1),('player',2)]:
            t.clone_selected(3,mode,15)
            self.assertEqual(calls[-2],((),{}))
            self.assertEqual(calls[-1],((6,),dict(a=3,kind=value,target=15)))
        t.replace_selected('zhyd');self.assertEqual(calls[-1],((7,),dict(b=int.from_bytes(b'zhyd','big'))))
    def test_clone_bad_input_and_partial_lock(self):
        t=LegacyTrainer();calls=[];t._request=lambda *a,**kw:calls.append((a,kw))
        for args in [(0,), (201,), (True,), (1,'bad'), (1,'player',28)]:
            with self.assertRaises(ValueError):t.clone_selected(*args)
        for raw in ('','abc','abcde','中hyd','A!b0',123):
            with self.assertRaises(ValueError):t.replace_selected(raw)
        self.assertEqual(calls,[]);t.needs_read=True
        with self.assertRaises(RuntimeError):t.clone_selected()
        with self.assertRaises(RuntimeError):t.replace_selected()
        self.assertEqual(calls,[])
    def test_new_controls_validate_then_read_fresh_selection(self):
        t=LegacyTrainer();calls=[];t._request=lambda *a,**kw:calls.append((a,kw))
        for fn,args in [(t.teleport_selected,(4,)),(t.teleport_selected,(True,0)),
                        (t.teleport_selected,(-32769,0)),(t.fill_army,('other',)),
                        (t.freeze_army,('all',1)),(t.clone_selected,(4,'self',0,'ring',31))]:
            with self.subTest(args=args),self.assertRaises(ValueError):fn(*args)
        self.assertEqual(calls,[])
        t.teleport_selected();t.teleport_selected(-40,30)
        t.fill_army('heroes');t.freeze_army('nonheroes',True);t.restore_army()
        t.clone_selected(4,'self',0,'ring',128)
        self.assertEqual(calls[::2],[((),{})]*6)
        self.assertEqual(calls[1::2],[
            ((10,),{}),((10,),dict(kind=1,a=-40,b=30)),((11,),dict(kind=1)),
            ((12,),dict(kind=2,a=1)),((13,),{}),((6,),dict(a=4,kind=0,target=0,b=2,c=128)),
        ])

    def test_new_native_signatures(self):
        data=json.loads(Path('profile.json').read_text('utf8'))['natives']
        for name,signature in {
            'SetUnitPosition':'(Hunit;RR)V','GetCameraTargetPositionX':'()R','GetCameraTargetPositionY':'()R',
            'GroupEnumUnitsOfPlayer':'(Hgroup;Hplayer;Hboolexpr;)V','IsUnitHidden':'(Hunit;)B',
            'SetUnitX':'(Hunit;R)V','SetUnitY':'(Hunit;R)V',
            'CursorRay':'(P,vec3*,I)B:internal-thiscall',
        }.items():
            self.assertEqual(data[name]['signature'],signature)

    def test_elephant_native_signatures(self):
        data=json.loads(Path('profile.json').read_text('utf8'))['natives']
        for name,signature in {
            'SetUnitExploded':'(Hunit;B)V','KillUnit':'(Hunit;)V','SetUnitInvulnerable':'(Hunit;B)V',
            'BlzIsUnitInvulnerable':'(Hunit;)B','UnitResetCooldown':'(Hunit;)V','FogEnable':'(B)V',
            'FogMaskEnable':'(B)V','IsFogEnabled':'()B','IsFogMaskEnabled':'()B',
            'UnitInventorySize':'(Hunit;)I','UnitAddItemById':'(Hunit;I)Hitem;','IsItemOwned':'(Hitem;)B',
        }.items():
            self.assertEqual(data[name]['signature'],signature)

    def test_elephant_actions_route_to_fresh_selection_and_validate_toggles(self):
        t=LegacyTrainer()
        t._request=Mock()
        for method in (t.set_map_revealed,t.set_selected_invulnerable):
            with self.assertRaises(ValueError):method(1)
        t._request.assert_not_called()
        t.explode_selected()
        t.set_map_revealed(True);t.set_map_revealed(False)
        t.set_selected_invulnerable(True);t.set_selected_invulnerable(False)
        t.reset_selected_cooldown();t.duplicate_selected_inventory()
        self.assertEqual(t._request.call_args_list[::2],[call()]*7)
        self.assertEqual(t._request.call_args_list[1::2],[
            call(15),call(16,kind=1),call(16,kind=0),call(17,kind=1),call(17,kind=0),call(18),call(19),
        ])

    def test_armor_status_feedback_allows_clearing_preexisting_invulnerability(self):
        t=LegacyTrainer()
        self.assertIn('护甲状态设为无敌',t._data(Packet(action=17,kind=1,applied=1))['message'])
        self.assertIn('解除 1 个选中单位的无敌',t._data(Packet(action=17,kind=0,applied=1))['message'])
        self.assertIn('没有需要解除无敌',t._data(Packet(action=17,kind=0,applied=0))['message'])

    def test_extended_routes_and_input_validation(self):
        t=LegacyTrainer()
        t._request=Mock()
        for fn,args in ((t.add_selected_item,('rock!',)),(t.set_selected_scale,('NaN',)),
                        (t.set_selected_scale,(True,)),(t.set_selected_item_charges,(0,)),
                        (t.set_selected_ability_level,('AOsh',256)),(t.grant_preset_tech,('技Rst',))):
            with self.subTest(fn=fn.__name__),self.assertRaises(ValueError):fn(*args)
        t._request.assert_not_called()
        t.drop_selected_inventory()
        t.add_selected_item('ckng')
        t.set_selected_item_charges(99)
        t.set_selected_scale('1.375')
        t.add_selected_ability('AOsh')
        t.set_selected_ability_level('AOsh',3)
        t.remove_selected_ability('AOsh')
        t.toggle_selected_player_control()
        t.add_standard_auras()
        t.add_standard_passives()
        t.enable_no_defeat()
        t.call_reinforcement('hcth')
        t.grant_preset_item('amrc')
        t.grant_preset_tech('Rost')
        raw=lambda code:int.from_bytes(code,'big')
        self.assertEqual(t._request.call_args_list[::2],[call()]*14)
        self.assertEqual(t._request.call_args_list[1::2],[
            call(20),call(21,a=raw(b'ckng')),call(22,b=99),call(23,b=1375),
            call(24,a=raw(b'AOsh')),call(25,a=raw(b'AOsh'),b=3),call(26,a=raw(b'AOsh')),
            call(27),call(28),call(29),call(30),call(31,a=raw(b'hcth')),
            call(32,a=raw(b'amrc')),call(33,a=raw(b'Rost')),
        ])

    def test_classic_routes_include_exact_player_and_tech_payload(self):
        t=LegacyTrainer()
        t._request=Mock()
        t.max_selected_hero_level();t.add_selected_skill_point();t.delete_selected_units()
        t.create_ground_item('phea');t.upgrade_selected_abilities()
        t.max_player_tech(3,('Rost','Rost','Rhme'))
        t.fill_player_resources(3);t.revive_player_heroes(3)
        self.assertEqual(t._request.call_args_list[::2],[call()]*8)
        actual=t._request.call_args_list[1::2]
        self.assertEqual(actual[:5],[call(34),call(35),call(36),call(37,a=int.from_bytes(b'phea','big')),call(38)])
        args,values=actual[5]
        self.assertEqual(args,(39,))
        self.assertEqual((values['target'],values['tech_count']),(3,2))
        self.assertEqual(list(values['tech_codes'][:3]),[int.from_bytes(b'Rost','big'),int.from_bytes(b'Rhme','big'),0])
        self.assertEqual(len(values['tech_codes']),MAX_TECH_CODES)
        self.assertEqual(actual[6:],[call(40,target=3),call(41,target=3)])
        t._request.reset_mock()
        for fn,args in ((t.max_player_tech,(3,())),(t.revive_player_heroes,(28,)),(t.create_ground_item,('坏id',))):
            with self.subTest(fn=fn.__name__),self.assertRaises(ValueError):fn(*args)
        t._request.assert_not_called()

    def test_catalog_selects_localized_entries_and_custom_ids(self):
        raw=b'ID;PWXL\nC;X2;Y1;K"unitID"\nC;Y2;K"hfoo"\nC;Y3;K"Hpal"\nE\n'
        self.assertEqual(_codes(raw,'unitid'),{'hfoo','Hpal'})
        names=_names('[hfoo]\nName=步兵\n[Hpal]\nName="圣骑士"\n'.encode())
        self.assertIn('步兵 [hfoo]',display_choices(names))
        self.assertEqual(choice_code('步兵 [hfoo]'),'hfoo')
        self.assertEqual(choice_code(' Hpal '),'Hpal')
        with self.assertRaises(ValueError):choice_code('步兵')
        pack=lambda *numbers:struct.pack('<'+'I'*len(numbers),*numbers)
        changes=pack(2,0,1)+b'hfooX001'+pack(1)+b'unam'+pack(3)+b'New unit\0X001'
        self.assertEqual(_map_objects(changes,False,b'unam'),{'X001':('hfoo','New unit')})
        with self.assertRaises(ValueError):_map_objects(changes[:-1],False,b'unam')

    def test_classic_native_signatures(self):
        specs=json.loads(Path('profile.json').read_text('utf8'))['natives']
        for name,sig in {
            'ReadMiscInt':'(P,P,I)I:internal-cdecl','GetPlayerTechMaxAllowed':'(Hplayer;I)I',
            'GetItemX':'(Hitem;)R','GetItemY':'(Hitem;)R','ReviveHero':'(Hunit;RRB)B',
        }.items():
            self.assertEqual(specs[name]['signature'],sig)

    def test_extended_hotkeys_include_six_distinct_numpad_keys(self):
        ui=Mock()
        ui.closing=ui.offline=ui.busy=False
        ui.pid=123
        ui.held=set()
        ui.revive_shortcut=ReviveShortcut()
        ui.hotkeys.get.return_value=True
        def foreground_pid(_window,pointer):
            pointer._obj.value=ui.pid
        ui.user32.GetWindowThreadProcessId.side_effect=foreground_pid
        for key in [ord(k) for k in 'TYFPGHJI']+list(range(0x61,0x67)):
            with self.subTest(key=key):
                ui.user32.GetAsyncKeyState.side_effect=lambda vk:0x8000 if vk in {0x11,key} else 0
                TrainerWindow._poll_hotkeys(ui)
                TrainerWindow._poll_hotkeys(ui)
                ui.user32.GetAsyncKeyState.side_effect=lambda vk:0x8000 if vk==0x11 else 0
                TrainerWindow._poll_hotkeys(ui)
        ui.user32.GetAsyncKeyState.side_effect=lambda key:0x8000 if key in {0x11,ord('1')} else 0
        TrainerWindow._poll_hotkeys(ui)
        self.assertEqual(ui._run_extended.call_args_list,[call(i,True) for i in range(14)])
        self.assertEqual(len(EXTENDED_ACTIONS),14)

    def test_extended_native_signatures(self):
        specs=json.loads(Path('profile.json').read_text('utf8'))['natives']
        for name,sig in {
            'UnitRemoveAbility':'(Hunit;I)B','SetUnitScale':'(Hunit;RRR)V',
            'GetPlayerAlliance':'(Hplayer;Hplayer;Halliancetype;)B',
            'SetPlayerAlliance':'(Hplayer;Hplayer;Halliancetype;B)V',
            'GetPlayerTechCount':'(Hplayer;IB)I','SetPlayerTechResearched':'(Hplayer;II)V',
            'IsNoDefeatCheat':'()B','RunCheatCommand':'(P)I:internal-cdecl',
            'TimedGameText':'(P,R,R,P,R,I)V:internal-thiscall','TimedGameTextPanels':'layout-evidence',
        }.items():
            self.assertEqual(specs[name]['signature'],sig)

    def test_control_status_shows_grants_and_restores_separately(self):
        t=LegacyTrainer()
        mixed=t._data(Packet(action=27,applied=2,warnings=1))['message']
        self.assertIn('已获得 1 名玩家',mixed)
        self.assertIn('丧失对方控制权。已恢复 1 名玩家',mixed)
        restored=t._data(Packet(action=27,applied=1,warnings=0x101))['message']
        self.assertIn('丧失对方控制权',restored)
        self.assertIn('游戏内提示当前不可用',restored)
        self.assertNotIn('已获得',restored)

    def test_elephant_hotkeys_use_expected_modifiers_and_dispatch_once(self):
        ui=Mock()
        ui.closing=ui.offline=ui.busy=False
        ui.pid=123
        ui.held=set()
        ui.revive_shortcut=ReviveShortcut()
        ui.hotkeys.get.return_value=True
        front=ui.pid
        pressed=set()
        def foreground_pid(_window,pointer):
            pointer._obj.value=front
        ui.user32.GetWindowThreadProcessId.side_effect=foreground_pid
        ui.user32.GetAsyncKeyState.side_effect=lambda key: 0x8000 if key in pressed else 0
        for keys in ({0x24,0x11},{0x23,0x10},{ord('W')},{0x11,0x12,ord('W')}):
            pressed=keys
            TrainerWindow._poll_hotkeys(ui)
        ui._enqueue.assert_not_called()
        front=999
        pressed={0x24}
        TrainerWindow._poll_hotkeys(ui)
        ui._enqueue.assert_not_called()
        front=ui.pid
        for keys in ({0x24},{0x23},{0x11,ord('W')},{0x11,ord('E')},
                     {0x11,ord('R')},{0x11,ord('Z')},{0x11,ord('D')}):
            pressed=keys
            TrainerWindow._poll_hotkeys(ui)
            TrainerWindow._poll_hotkeys(ui)
        self.assertEqual(ui._enqueue.call_args_list,[
            call('set_map_revealed',(True,),'开图'),call('set_map_revealed',(False,),'关图'),
            call('explode_selected',(),'瞬间爆炸目标单位'),call('set_selected_invulnerable',(True,),'无敌'),
            call('set_selected_invulnerable',(False,),'取消无敌'),call('reset_selected_cooldown',(),'重置冷却'),
            call('duplicate_selected_inventory',(),'复制背包物品'),
        ])

    def test_teleport_hotkey_requires_game_foreground_and_a_fresh_press(self):
        ui=Mock()
        ui.closing=ui.offline=ui.busy=False
        ui.pid=123
        ui.held=set()
        ui.revive_shortcut=ReviveShortcut()
        ui.hotkeys.get.return_value=True
        front=999
        pressed={0x11,ord('X')}
        def foreground_pid(_window, pointer):
            pointer._obj.value=front
        ui.user32.GetWindowThreadProcessId.side_effect=foreground_pid
        ui.user32.GetAsyncKeyState.side_effect=lambda key: 0x8000 if key in pressed else 0
        TrainerWindow._poll_hotkeys(ui)
        ui._teleport.assert_not_called()
        front=123
        TrainerWindow._poll_hotkeys(ui)
        TrainerWindow._poll_hotkeys(ui)
        ui._teleport.assert_called_once_with(True)
        pressed.remove(ord('X'))
        TrainerWindow._poll_hotkeys(ui)
        pressed.add(ord('X'))
        ui.busy=True
        TrainerWindow._poll_hotkeys(ui)
        ui.busy=False
        TrainerWindow._poll_hotkeys(ui)
        ui._teleport.assert_called_once_with(True)

    def test_revive_chord_accepts_either_order_and_consumes_both_letters(self):
        for first,second in (('F','H'),('H','F')):
            with self.subTest(first=first):
                ui=Mock()
                ui.closing=ui.offline=ui.busy=False
                ui.pid=123
                ui.held=set()
                ui.revive_shortcut=ReviveShortcut()
                ui.hotkeys.get.return_value=True
                def foreground_pid(_window,pointer):
                    pointer._obj.value=ui.pid
                ui.user32.GetWindowThreadProcessId.side_effect=foreground_pid
                for keys in ({0x11,ord(first)},{0x11,ord(first),ord(second)},
                             {0x11,ord(first),ord(second)},{0x11,ord(second)},{0x11},set()):
                    ui.user32.GetAsyncKeyState.side_effect=lambda key:0x8000 if key in keys else 0
                    TrainerWindow._poll_hotkeys(ui)
                ui._classic_player_action.assert_called_once_with('revive_player_heroes','复活阵亡英雄',hotkey=True)
                ui._run_extended.assert_not_called()

    def test_pending_single_shortcut_discarded_during_focus_or_busy_transition(self):
        shortcut=ReviveShortcut()
        self.assertEqual(shortcut.update(1,True),0)
        shortcut.suspend()
        self.assertEqual(shortcut.update(0,True),0)
        self.assertEqual(shortcut.update(2,True),0)
        shortcut.suspend(2)
        self.assertEqual(shortcut.update(2,True),0)
        self.assertEqual(shortcut.update(0,True),0)
        self.assertEqual(shortcut.update(2,True),0)
        self.assertEqual(shortcut.update(0,True),2)

    def test_revive_uses_mouse_retry_for_same_player(self):
        trainer=LegacyTrainer()
        pending=MouseLocationUnavailable(Packet(error=133,stage=1324))
        complete={'applied':2}
        trainer._request=Mock(side_effect=[{},pending,complete])
        with patch('legacy_backend.time.sleep') as wait:
            self.assertIs(trainer.revive_player_heroes(3),complete)
        self.assertEqual(trainer._request.call_args_list,[call(),call(41,target=3),call(41,target=3)])
        wait.assert_called_once()
        message=trainer._data(Packet(action=41,applied=2,actual_x=123.5,actual_y=-226.25))['message']
        self.assertIn('鼠标位置复活 2 名',message)
        self.assertIn('(123.50, -226.25)',message)

    def test_revive_button_and_hotkey_share_the_selected_player(self):
        ui=Mock()
        ui.classic_players={'玩家 4':3}
        ui.classic_player.get.return_value='玩家 4'
        ui._with_input.side_effect=lambda submit:submit()
        for hotkey in (False,True):
            TrainerWindow._classic_player_action(ui,'revive_player_heroes','复活阵亡英雄',hotkey=hotkey)
        self.assertEqual(ui._mouse_submit.call_args_list,[
            call('revive_player_heroes',(3,),'复活阵亡英雄',hotkey=False),
            call('revive_player_heroes',(3,),'复活阵亡英雄',hotkey=True),
        ])

    def test_delayed_mouse_input_retries_one_selected_action(self):
        trainer=LegacyTrainer()
        pending=MouseLocationUnavailable(Packet(error=133,stage=1324))
        complete={'applied':1,'target_point':[10.125,-7.625]}
        for name,action,fields in [('teleport_selected',10,{}),
                                  ('clone_selected',6,dict(a=1,kind=0,target=0))]:
            trainer._request=Mock(side_effect=[{},pending,pending,complete])
            with patch('legacy_backend.time.sleep') as wait:
                self.assertIs(getattr(trainer,name)(),complete)
            self.assertEqual(trainer._request.call_args_list,[call()]+[call(action,**fields)]*3)
            self.assertEqual(wait.call_count,2)

    def test_pending_mouse_input_is_bounded_and_logged_once(self):
        trainer=LegacyTrainer()
        pending=MouseLocationUnavailable(Packet(error=133,stage=1324))
        trainer._request=Mock(side_effect=[{}]+[pending]*MOUSE_ATTEMPTS)
        trainer._log_error=Mock()
        with patch('legacy_backend.time.sleep') as wait,self.assertRaises(MouseLocationUnavailable):
            trainer.teleport_selected()
        self.assertEqual(trainer._request.call_count,1+MOUSE_ATTEMPTS)
        self.assertEqual(wait.call_count,MOUSE_ATTEMPTS-1)
        trainer._log_error.assert_called_once_with(pending.reply)

    def test_background_and_uncertain_commands_never_retry(self):
        trainer=LegacyTrainer()
        errors=[MouseLocationUnavailable(Packet(error=132,stage=1321)),
                MouseLocationUnavailable(Packet(error=133,stage=1324,applied=1)),
                RuntimeError('selection changed')]
        for error in errors:
            with self.subTest(error=error), patch('legacy_backend.time.sleep') as wait:
                trainer._request=Mock(side_effect=[{},error])
                with self.assertRaises(RuntimeError) as caught:
                    trainer.teleport_selected()
                self.assertIs(caught.exception,error)
                self.assertEqual(trainer._request.call_args_list,[call(),call(10)])
                wait.assert_not_called()

    def test_mouse_warning_does_not_create_modal_and_reenables_controls(self):
        ui=Mock()
        ui.closing=False
        ui.results=queue.Queue()
        status='游戏尚未更新鼠标落点，请在目标地面稍停再按一次。'
        ui.results.put(('mouse_unavailable',status,'瞬间移动'))
        with patch('ui.messagebox.showerror') as modal:
            TrainerWindow._drain_results(ui)
            modal.assert_not_called()
            ui.status.set.assert_called_once_with(f'瞬间移动已跳过。{status}')
            ui._set_busy.assert_called_once_with(False)
            ui.results.put(('error','unexpected failure','瞬间移动'))
            TrainerWindow._drain_results(ui)
            modal.assert_called_once()

    def test_building_teleport_reports_aligned_and_actual_position(self):
        trainer=LegacyTrainer()
        reply=Packet(action=10,warnings=16,applied=1,requested_x=-5343.2,requested_y=-2984.64,
                     actual_x=-5312,actual_y=-2944)
        result=trainer._data(reply)
        self.assertEqual(result['first_actual_point'],[-5312,-2944])
        self.assertIn('占地网格对齐',result['message'])
        reply.applied=0
        self.assertIn('当前的占地网格',trainer._data(reply)['message'])

if __name__=='__main__':unittest.main()
