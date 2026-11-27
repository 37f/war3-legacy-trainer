#include <stdio.h>
#include <string.h>
#include "legacy_protocol.h"

enum { ITEM_A=0x70686561,ITEM_B=0x72756E65,UNIT_TYPE=0x48616D67,AVUL=0x4176756c,
       TECH=0x526f7374,ABILITY=0x414f7368,SKIPPED_AURA=0x414f7232 };
typedef struct {uint32_t raw;int level;} FixtureAbility;
typedef struct {
    uintptr_t object;
    int dead,hidden,invulnerable,exploded,cooldown,size;
    int armor,armor_type;
    int hero,level,points,positioned;
    float x,y;
    float scale;
    uint32_t slots[6];
    FixtureAbility abilities[20];
} FixtureUnit;
typedef struct {uint32_t type;int charges,owned;} FixtureItem;
static FixtureUnit units[5];
static FixtureItem items[32];
static uint32_t next_item,kill_failure,remove_on_kill,fail_copy_at,reuse_original,alter_original;
static unsigned assertions,failures,writes,fog_writes,mask_writes,add_calls,ground_items;
static uint32_t fixture_session;
static int fog,mask,ignore_mask,ignore_invulnerable;
static int alliance[3][3][8],no_defeat,cheat_rejected,tech,mouse_error;
static int notices,notice_unavailable,blocked_alliance;
static uint32_t spawned_type,skipped_ability;
static float spawn_x,spawn_y;
static int map_max,player_states[8],group_members;
static float item_x,item_y;
static unsigned mouse_reads;
static int block_revive_x;
#define CHECK(expr) do {assertions++;if(!(expr)){failures++;fprintf(stderr,"line %d: %s\n",__LINE__,#expr);}} while(0)

static uintptr_t __cdecl resolve(uint32_t h){return units[h].object;}
static uint32_t __cdecl type_id(uint32_t h){return resolve(h)?(h==4 && spawned_type?spawned_type:UNIT_TYPE):0;}
static uint32_t __cdecl local_player(void){return 1;}
static uint32_t __cdecl player(int slot){return (uint32_t)slot+1;}
static uint32_t __cdecl owner(uint32_t h){return h%2+1;}
static int __cdecl owner_id(uint32_t h){return h-1;}
static uint32_t real_bits(float value){
    union {float value;uint32_t bits;} result;
    result.value=value;return result.bits;
}
static uint32_t __cdecl state(uint32_t h,int kind){
    (void)kind;
    return real_bits(units[h].dead?0.f:150.f);
}
static uint32_t __cdecl unit_x(uint32_t h){return real_bits(units[h].positioned?units[h].x:(h==4 && spawned_type?spawn_x:100.f*h+.5f));}
static uint32_t __cdecl unit_y(uint32_t h){return real_bits(units[h].positioned?units[h].y:(h==4 && spawned_type?spawn_y:-150.f*h-.75f));}
static void __cdecl set_unit_x(uint32_t h,float* x){if(!block_revive_x)units[h].x=*x;}
static void __cdecl set_unit_y(uint32_t h,float* y){units[h].y=*y;}
static unsigned char __cdecl is_type(uint32_t h,int t){return t==0?units[h].hero:t==1 && units[h].dead;}
static unsigned char __cdecl hidden(uint32_t h){return units[h].hidden;}
static void __cdecl mark_exploded(uint32_t h,int flag){writes++;units[h].exploded=flag;}
static void __cdecl kill(uint32_t h){
    writes++;CHECK(units[h].exploded==1);
    if(h==kill_failure)return;
    units[h].dead=1;
    if(h==remove_on_kill)units[h].object=0;
}
static unsigned char __cdecl invulnerable(uint32_t h){return units[h].invulnerable;}
/* Faithfully model the inverted result in the supplied 1.29.2 PE. */
static unsigned char __cdecl native_invulnerable_query(uint32_t h){return !units[h].invulnerable;}
static void __cdecl set_invulnerable(uint32_t h,int enabled){
    writes++;if(!ignore_invulnerable)units[h].invulnerable=enabled;
}
static void __cdecl reset_cooldown(uint32_t h){writes++;units[h].cooldown=0;}
static unsigned char __cdecl fog_enabled(void){return fog;}
static unsigned char __cdecl mask_enabled(void){return mask;}
static void __cdecl fog_set(int enabled){fog_writes++;fog=enabled;}
static void __cdecl mask_set(int enabled){mask_writes++;if(!ignore_mask)mask=enabled;}
static int __cdecl inventory_size(uint32_t h){return units[h].size;}
static uint32_t __cdecl item_slot(uint32_t h,int slot){return units[h].slots[slot];}
static uint32_t __cdecl item_type(uint32_t i){return items[i].type;}
static int __cdecl item_charges(uint32_t i){return items[i].charges;}
static unsigned char __cdecl item_owned(uint32_t i){return items[i].owned;}
static void __cdecl item_set_charges(uint32_t i,int charges){writes++;items[i].charges=charges;}
static void __cdecl detach_item(uint32_t h,uint32_t item){
    writes++;
    for(int slot=0;slot<units[h].size;slot++){
        if(units[h].slots[slot]!=item)continue;
        units[h].slots[slot]=0;items[item].owned=0;ground_items++;
        return;
    }
}
static uint32_t __cdecl add_item(uint32_t h,uint32_t raw){
    add_calls++;
    if(add_calls==fail_copy_at)return 0;
    if(reuse_original)return reuse_original;
    if(alter_original)items[alter_original].charges++;
    for(int slot=0;slot<units[h].size;slot++){
        if(!units[h].slots[slot]){
            uint32_t item=next_item++;
            items[item]=(FixtureItem){raw,1,1};
            units[h].slots[slot]=item;return item;
        }
    }
    CHECK(0);return 0;
}
static uint32_t __cdecl create_item(uint32_t raw,float* x,float* y){
    CHECK((*x==200.5f && *y==-300.75f) || (*x==123.5f && *y==-226.25f));
    item_x=*x;item_y=*y;
    ground_items++;
    uint32_t item=next_item++;
    items[item]=(FixtureItem){raw,1,0};
    return item;
}
static FixtureAbility* find_ability(uint32_t unit,uint32_t code){
    for(unsigned i=0;i<20;i++)if(units[unit].abilities[i].raw==code)return &units[unit].abilities[i];
    return NULL;
}
static int __cdecl ability_level(uint32_t unit,uint32_t code){
    FixtureAbility* ability=find_ability(unit,code);return ability?ability->level:0;
}
static unsigned char __cdecl add_ability(uint32_t unit,uint32_t code){
    if(code==skipped_ability || find_ability(unit,code))return 0;
    FixtureAbility* slot=find_ability(unit,0);
    if(!slot)return 0;
    *slot=(FixtureAbility){code,1};writes++;
    return 1;
}
static unsigned char __cdecl remove_ability(uint32_t unit,uint32_t code){
    FixtureAbility* slot=find_ability(unit,code);
    if(!slot)return 0;
    *slot=(FixtureAbility){0};writes++;
    if(code==AVUL)units[unit].invulnerable=0;
    return 1;
}
static int __cdecl set_ability_level(uint32_t unit,uint32_t code,int level){
    FixtureAbility* slot=find_ability(unit,code);
    if(!slot || level>4)return 0;
    slot->level=level;writes++;return level;
}
static void __cdecl set_scale(uint32_t h,float* x,float* y,float* z){
    CHECK(*x==*y && *y==*z);writes++;units[h].scale=*x;
}
static unsigned char __cdecl get_alliance(uint32_t a,uint32_t b,int type){return alliance[a][b][type];}
static void __cdecl set_alliance(uint32_t a,uint32_t b,int type,int value){
    writes++;if(type!=blocked_alliance)alliance[a][b][type]=value;
}
static int show_notice(const Packet* p,const char* text){
    CHECK(p->action==PLAYER_CONTROL && !strcmp(text,"丧失对方控制权"));
    notices++;
    return !notice_unavailable;
}
static int __cdecl tech_count(uint32_t player,uint32_t raw,int specific){
    CHECK(player==1 && specific==1);return raw==TECH?tech:0;
}
static void __cdecl set_tech(uint32_t player,uint32_t raw,int level){
    CHECK(player==1);writes++;if(raw==TECH)tech=level;
}
static unsigned char __cdecl no_defeat_enabled(void){return no_defeat;}
static int __cdecl run_cheat(const char* command){
    CHECK(!strcmp(command,"strengthandhonor"));writes++;
    if(!cheat_rejected)no_defeat=1;
    return !cheat_rejected;
}
static int read_mouse(Packet* p,float* x,float* y){
    (void)p;
    mouse_reads++;
    if(mouse_error)return mouse_error;
    *x=123.5f;*y=-226.25f;return 0;
}
static uint32_t __cdecl create_unit(uint32_t player,int raw,float* x,float* y,float* facing){
    CHECK(player==1 && *facing==270.f);
    spawned_type=(uint32_t)raw;spawn_x=*x;spawn_y=*y;
    writes++;return 4;
}
static int __cdecl misc_int(const char* section,const char* key,int fallback){
    CHECK(!strcmp(section,"Misc") && !strcmp(key,"MaxHeroLevel") && !fallback);
    return map_max;
}
static int __cdecl hero_level(uint32_t h){return units[h].level;}
static void __cdecl set_hero_level(uint32_t h,int level,int effect){
    CHECK(units[h].hero && level==map_max && effect==1);writes++;units[h].level=level;
}
static int __cdecl skill_points(uint32_t h){return units[h].points;}
static unsigned char __cdecl add_points(uint32_t h,int count){writes++;units[h].points+=count;return 1;}
static void __cdecl remove_unit(uint32_t h){writes++;units[h].object=0;}
static uint32_t __cdecl ground_x(uint32_t item){(void)item;return real_bits(item_x);}
static uint32_t __cdecl ground_y(uint32_t item){(void)item;return real_bits(item_y);}
static int __cdecl tech_max(uint32_t who,uint32_t raw){CHECK(who==1);return raw==TECH?3:0x7fffffff;}
static int __cdecl player_state(uint32_t who,int key){CHECK(who==1);return player_states[key];}
static void __cdecl set_player_state(uint32_t who,int key,int value){
    CHECK(who==1);writes++;player_states[key]=value;
}
static uint32_t __cdecl create_group(void){return 11;}
static void __cdecl destroy_group(uint32_t group){CHECK(group==11);group_members=0;}
static void __cdecl enum_player_group(uint32_t group,uint32_t who,uint32_t filter){
    CHECK(group==11 && who==1 && !filter);
    group_members=(1<<1)|(1<<2)|(1<<3)|(1<<4);
}
static uint32_t __cdecl first_group(uint32_t group){
    if(group!=11)return 0;
    for(unsigned h=1;h<=4;h++)if(group_members&(1<<h))return h;
    return 0;
}
static void __cdecl remove_from_group(uint32_t group,uint32_t h){
    CHECK(group==11);group_members&=~(1<<h);
}
static unsigned char __cdecl revive(uint32_t h,float* x,float* y,int effect){
    CHECK(units[h].hero && units[h].dead && *x==123.5f && *y==-226.25f && effect==1);
    writes++;units[h].dead=0;units[h].positioned=1;
    units[h].x=*x+4;units[h].y=*y-2;
    return 1;
}
static int read_abilities(uint32_t h,AbilityRow* out,uint32_t* count,uint32_t* items){
    *count=*items=0;
    for(unsigned i=0;i<20;i++){
        FixtureAbility current=units[h].abilities[i];
        if(!current.raw)continue;
        unsigned flag=current.raw==ITEM_A?0x20:0;
        if(flag)(*items)++;
        out[(*count)++]=(AbilityRow){current.raw,(uint32_t)current.level,flag};
    }
    return 0;
}
static NativeFns n={
    .ResolveUnit=resolve,.GetUnitTypeId=type_id,.GetOwningPlayer=owner,.GetPlayerId=owner_id,.GetLocalPlayer=local_player,.Player=player,
    .GetUnitState=state,.IsUnitType=is_type,.IsUnitHidden=hidden,.SetUnitExploded=mark_exploded,.KillUnit=kill,
    .BlzIsUnitInvulnerable=native_invulnerable_query,.SetUnitInvulnerable=set_invulnerable,.UnitResetCooldown=reset_cooldown,
    .IsFogEnabled=fog_enabled,.IsFogMaskEnabled=mask_enabled,.FogEnable=fog_set,.FogMaskEnable=mask_set,
    .UnitInventorySize=inventory_size,.UnitItemInSlot=item_slot,.GetItemTypeId=item_type,
    .GetItemCharges=item_charges,.UnitAddItemById=add_item,.IsItemOwned=item_owned,
    .GetUnitX=unit_x,.GetUnitY=unit_y,.SetUnitX=set_unit_x,.SetUnitY=set_unit_y,.CreateItem=create_item,
    .UnitRemoveItem=detach_item,.SetItemCharges=item_set_charges,
    .GetUnitAbilityLevel=ability_level,.UnitAddAbility=add_ability,.UnitRemoveAbility=remove_ability,
    .SetUnitAbilityLevel=set_ability_level,.SetUnitScale=set_scale,
    .GetPlayerAlliance=get_alliance,.SetPlayerAlliance=set_alliance,.ShowGameNotice=show_notice,
    .GetPlayerTechCount=tech_count,.SetPlayerTechResearched=set_tech,
    .IsNoDefeatCheat=no_defeat_enabled,.RunCheatCommand=run_cheat,
    .ReadMouseWorld=read_mouse,.CreateUnit=create_unit,
    .ReadMiscInt=misc_int,.GetHeroLevel=hero_level,.SetHeroLevel=set_hero_level,
    .GetHeroSkillPoints=skill_points,.UnitModifySkillPoints=add_points,.RemoveUnit=remove_unit,
    .GetItemX=ground_x,.GetItemY=ground_y,.ReadAbilities=read_abilities,
    .GetPlayerTechMaxAllowed=tech_max,.GetPlayerState=player_state,.SetPlayerState=set_player_state,
    .CreateGroup=create_group,.DestroyGroup=destroy_group,.GroupEnumUnitsOfPlayer=enum_player_group,
    .FirstOfGroup=first_group,.GroupRemoveUnit=remove_from_group,.ReviveHero=revive,
};
static Packet start(unsigned action,unsigned kind,unsigned count){
    memset(units,0,sizeof(units));memset(items,0,sizeof(items));
    writes=fog_writes=mask_writes=add_calls=ground_items=0;
    kill_failure=remove_on_kill=fail_copy_at=reuse_original=alter_original=0;
    fog=mask=1;ignore_mask=ignore_invulnerable=0;next_item=8;
    memset(alliance,0,sizeof(alliance));tech=no_defeat=cheat_rejected=mouse_error=0;
    notices=notice_unavailable=blocked_alliance=0;
    spawned_type=skipped_ability=0;
    memset(player_states,0,sizeof(player_states));map_max=17;group_members=0;
    block_revive_x=0;mouse_reads=0;
    Packet p={.action=action,.kind=kind,.nonce=++fixture_session,.world=12,.expected_world=12,.unit_count=count,.expected_count=count};
    p.player_count=2;p.expected_player=1;
    p.players[0]=(PlayerRow){.slot=0,.handle=1,.state=1};
    p.players[1]=(PlayerRow){.slot=1,.handle=2,.state=1};
    for(unsigned i=0;i<4;i++){
        uint32_t h=i+1;
        units[h]=(FixtureUnit){.object=0x100+h,.cooldown=20,.size=6,.armor=7,.armor_type=3};
        if(i>=count)continue;
        p.units[i]=(UnitRow){.handle=h,.type=UNIT_TYPE,.owner=(uint32_t)owner_id(owner(h))};
        p.expected_units[i]=h;p.expected_types[i]=UNIT_TYPE;p.expected_owners[i]=p.units[i].owner;
    }
    return p;
}
static void prepare_inventory(void){
    units[1].slots[0]=1;units[1].slots[2]=2;units[2].size=1;units[2].slots[0]=3;
    items[1]=(FixtureItem){ITEM_A,7,1};items[2]=(FixtureItem){ITEM_B,0,1};items[3]=(FixtureItem){ITEM_A,5,1};
}
int main(void){
    Packet p=start(MAP_REVEAL,1,0);
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1);
    CHECK(!fog && !mask && fog_writes==1 && mask_writes==1);
    p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==0 && fog_writes==1 && mask_writes==1);
    p.kind=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && fog && mask);
    p=start(MAP_REVEAL,1,0);ignore_mask=1;
    CHECK(legacy_elephant_execute(&p,&n)==109 && p.applied==1 && !fog && mask);
    p=start(MAP_REVEAL,1,0);p.expected_world++;
    CHECK(legacy_elephant_execute(&p,&n)==105 && !fog_writes && !mask_writes);

    p=start(EXPLODE,0,3);units[2].hidden=1;units[3].dead=1;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && writes==2);
    CHECK(units[1].dead && !units[2].dead && !units[3].exploded && !units[4].dead);
    p=start(EXPLODE,0,2);p.expected_owners[1]^=1;
    CHECK(legacy_elephant_execute(&p,&n)==105 && !p.applied && !writes);
    p=start(EXPLODE,0,1);remove_on_kill=1;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && !resolve(1));
    p=start(EXPLODE,0,2);kill_failure=1;
    CHECK(legacy_elephant_execute(&p,&n)==109 && p.applied==1 && !units[2].dead);

    p=start(INVULNERABILITY,1,2);units[2].invulnerable=1;
    CHECK(native_invulnerable_query(1)==1 && native_invulnerable_query(2)==0);
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && invulnerable(1) && invulnerable(2) && !invulnerable(3));
    CHECK(native_invulnerable_query(1)==0);
    CHECK(units[1].armor==7 && units[1].armor_type==3);
    p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && !p.applied && writes==1);
    units[1].armor=9;
    p.kind=0;p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==2 && !invulnerable(1) && !invulnerable(2) && writes==3);
    CHECK(native_invulnerable_query(1)==1 && native_invulnerable_query(2)==1);
    CHECK(units[1].armor==9 && units[1].armor_type==3);
    p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && !p.applied && writes==3 && !invulnerable(2));
    p=start(INVULNERABILITY,1,2);ignore_invulnerable=1;
    CHECK(legacy_elephant_execute(&p,&n)==138 && p.applied==1 && !invulnerable(1) && writes==1);
    p.kind=0;p.applied=0;ignore_invulnerable=0;units[1].invulnerable=1;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && !invulnerable(1));
    p=start(INVULNERABILITY,1,1);
    CHECK(legacy_elephant_execute(&p,&n)==0 && invulnerable(1));
    ignore_invulnerable=1;p.kind=0;p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==138 && p.applied==1 && invulnerable(1));
    ignore_invulnerable=0;p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && !invulnerable(1));

    p=start(INVULNERABILITY,0,1);units[1].invulnerable=1;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && !invulnerable(1));
    p=start(INVULNERABILITY,0,1);units[1].invulnerable=1;ignore_invulnerable=1;
    units[1].abilities[0]=(FixtureAbility){AVUL,1};
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && !invulnerable(1) && !ability_level(1,AVUL));
    p=start(INVULNERABILITY,2,2);
    CHECK(legacy_elephant_execute(&p,&n)==106 && !p.applied && !writes);

    p=start(RESET_COOLDOWN,0,3);units[2].dead=1;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==2 && writes==2);
    CHECK(!units[1].cooldown && units[2].cooldown==20 && !units[3].cooldown && units[4].cooldown==20);

    p=start(DUPLICATE_ITEMS,0,2);prepare_inventory();
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==3 && add_calls==2 && ground_items==1);
    CHECK(units[1].slots[0]==1 && units[1].slots[2]==2 && units[2].slots[0]==3);
    CHECK(units[1].slots[1]==8 && units[1].slots[3]==9 && items[10].type==ITEM_A && !items[10].owned);
    CHECK(items[8].type==ITEM_A && items[9].type==ITEM_B && items[1].charges==7 && items[8].charges==1);
    p=start(DUPLICATE_ITEMS,0,1);
    CHECK(legacy_elephant_execute(&p,&n)==0 && !p.applied && !add_calls);
    p=start(DUPLICATE_ITEMS,0,2);prepare_inventory();fail_copy_at=2;
    CHECK(legacy_elephant_execute(&p,&n)==136 && p.applied==2 && add_calls==2 && !ground_items && units[1].slots[1]==8);
    p=start(DUPLICATE_ITEMS,0,2);prepare_inventory();reuse_original=3;
    CHECK(legacy_elephant_execute(&p,&n)==136 && add_calls==1);
    p=start(DUPLICATE_ITEMS,0,2);prepare_inventory();alter_original=1;
    CHECK(legacy_elephant_execute(&p,&n)==136 && add_calls==1);
    p=start(DUPLICATE_ITEMS,0,2);prepare_inventory();units[2].size=7;
    CHECK(legacy_elephant_execute(&p,&n)==120 && !p.applied && !add_calls);

    p=start(ADD_ITEM,0,2);prepare_inventory();p.a=ITEM_A;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==2 && p.warnings==1);
    CHECK(units[1].slots[0]==1 && units[1].slots[1]==8 && unit_x(2)==real_bits(200.5f));
    p=start(PRESET_ITEM,0,1);p.a=ITEM_B;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && items[units[1].slots[0]].type==ITEM_B);
    p=start(ITEM_CHARGES,0,2);prepare_inventory();p.b=27;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==3 && items[1].charges==27 && items[3].charges==27);
    p.action=DROP_ITEMS;p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==3 && ground_items==3 && !items[2].owned && !units[1].slots[2]);
    p=start(UNIT_SCALE,0,2);p.b=1375;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==2 && units[1].scale==1.375f && units[2].scale==1.375f);
    p.b=0;p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==106 && !p.applied);
    p=start(ADD_ABILITY,0,1);p.a=ABILITY;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && ability_level(1,ABILITY)==1);
    p.action=ABILITY_LEVEL;p.b=3;p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && ability_level(1,ABILITY)==3);
    p.action=REMOVE_ABILITY;p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && !ability_level(1,ABILITY));
    p=start(ALL_AURAS,0,1);skipped_ability=SKIPPED_AURA;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==8 && p.warnings==1 && ability_level(1,0x41486162)==3);
    p=start(ALL_PASSIVES,0,1);
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==8 && p.warnings==0 && ability_level(1,0x41496e76)==1);
    p=start(PLAYER_CONTROL,0,3);
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && writes==2 && !notices &&
        alliance[2][1][6] && alliance[2][1][7]);
    CHECK(!alliance[1][2][6] && !alliance[1][2][7] && owner(1)==2);
    p.applied=p.warnings=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && p.warnings==1 && notices==1 && writes==4 &&
        !alliance[2][1][6] && !alliance[2][1][7]);
    p=start(PLAYER_CONTROL,0,1);alliance[2][1][6]=1;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && writes==1 && alliance[2][1][7]);
    p.applied=p.warnings=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.warnings==1 && alliance[2][1][6] &&
        !alliance[2][1][7] && notices==1 && writes==2);
    p=start(PLAYER_CONTROL,0,1);alliance[2][1][6]=alliance[2][1][7]=1;
    CHECK(legacy_elephant_execute(&p,&n)==0 && !p.applied && !writes && !notices);
    p=start(PLAYER_CONTROL,0,1);
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1);
    blocked_alliance=7;p.applied=p.warnings=0;
    CHECK(legacy_elephant_execute(&p,&n)==109 && p.applied==1 && !p.warnings && !notices);
    blocked_alliance=0;p.applied=p.warnings=0;notice_unavailable=1;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.warnings==(CONTROL_NOTICE_UNAVAILABLE|1) &&
        notices==1 && !alliance[2][1][6] && !alliance[2][1][7]);
    p=start(PLAYER_CONTROL,0,1);
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1);
    legacy_control_observe(p.nonce,0);
    p.applied=p.warnings=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && !p.applied && !notices && alliance[2][1][6] && alliance[2][1][7]);
    p=start(NO_DEFEAT,0,0);
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && no_defeat);
    p.applied=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && !p.applied && writes==1);
    p=start(NO_DEFEAT,0,0);cheat_rejected=1;
    CHECK(legacy_elephant_execute(&p,&n)==140 && !no_defeat);
    p=start(REINFORCEMENT,0,0);p.a=UNIT_TYPE;mouse_error=MOUSE_INPUT_PENDING;
    CHECK(legacy_elephant_execute(&p,&n)==MOUSE_INPUT_PENDING && !p.applied && !spawned_type);
    mouse_error=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && p.created[0]==4 && p.created_count==1);
    CHECK(p.actual_x==123.5f && p.actual_y==-226.25f);
    p=start(PRESET_TECH,0,0);p.a=TECH;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && tech==1 && p.actual_x==1.f);
    p.applied=0;tech=3;
    CHECK(legacy_elephant_execute(&p,&n)==0 && !p.applied && tech==3);

    p=start(MAX_HERO_LEVEL,0,2);p.units[0].hero=units[1].hero=1;units[1].level=4;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && units[1].level==17 && !units[2].level);
    CHECK(p.actual_x==17.f);
    p.action=ADD_SKILL_POINT;p.applied=0;units[1].points=6;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && units[1].points==7 && !units[2].points);
    p=start(DELETE_UNIT,0,1);
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && !resolve(1) && resolve(2));
    p=start(DELETE_UNIT,0,2);p.expected_types[1]=0;
    CHECK(legacy_elephant_execute(&p,&n)==105 && !p.applied && resolve(1) && resolve(2));
    p=start(GROUND_ITEM,0,0);p.a=ITEM_A;mouse_error=MOUSE_INPUT_PENDING;
    CHECK(legacy_elephant_execute(&p,&n)==MOUSE_INPUT_PENDING && !p.applied && !ground_items);
    mouse_error=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && p.created_count==1 && ground_items==1);
    CHECK(p.actual_x==p.requested_x && p.actual_y==p.requested_y && items[p.created[0]].type==ITEM_A);
    p=start(UPGRADE_ABILITIES,0,1);
    units[1].abilities[0]=(FixtureAbility){ABILITY,2};
    units[1].abilities[1]=(FixtureAbility){ITEM_A,2};
    units[1].abilities[2]=(FixtureAbility){SKIPPED_AURA,4};
    units[1].abilities[3]=(FixtureAbility){ABILITY,2};
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && p.warnings==1);
    CHECK(ability_level(1,ABILITY)==3 && ability_level(1,ITEM_A)==2 && ability_level(1,SKIPPED_AURA)==4);
    p=start(ALL_TECH,0,0);p.tech_count=2;p.tech_codes[0]=TECH;p.tech_codes[1]=ABILITY;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==1 && tech==3 && p.warnings==1);
    p=start(ALL_TECH,0,0);p.tech_count=2;p.tech_codes[0]=p.tech_codes[1]=TECH;
    CHECK(legacy_elephant_execute(&p,&n)==106 && !p.applied && !writes);
    p=start(FILL_PLAYER_RESOURCES,0,0);player_states[1]=1400000;player_states[4]=35;player_states[5]=32;player_states[6]=100;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==2 && player_states[1]==1400000 && player_states[2]==1000000);
    CHECK(player_states[4]==100 && player_states[5]==32);
    p=start(REVIVE_HEROES,0,0);p.players[0].state=0;
    CHECK(legacy_elephant_execute(&p,&n)==110 && !p.applied);
    p=start(REVIVE_HEROES,0,0);
    mouse_error=MOUSE_UNAVAILABLE;
    CHECK(legacy_elephant_execute(&p,&n)==0 && !p.applied && !mouse_reads);
    p=start(REVIVE_HEROES,0,0);
    units[1].hero=units[1].dead=units[2].hero=units[2].dead=units[4].hero=units[4].dead=1;
    uintptr_t original_two=resolve(2),original_four=resolve(4);
    mouse_error=MOUSE_INPUT_PENDING;
    CHECK(legacy_elephant_execute(&p,&n)==MOUSE_INPUT_PENDING && !p.applied && !writes && units[2].dead);
    mouse_error=0;mouse_reads=0;
    CHECK(legacy_elephant_execute(&p,&n)==0 && p.applied==2 && mouse_reads==1 && !units[2].dead && units[1].dead && !units[4].dead);
    CHECK(resolve(2)==original_two && resolve(4)==original_four && p.created_count==0);
    CHECK(p.actual_x==123.5f && p.actual_y==-226.25f && p.actual_x==p.requested_x && p.actual_y==p.requested_y);
    CHECK(units[2].x==p.actual_x && units[2].y==p.actual_y && units[4].x==p.actual_x && units[4].y==p.actual_y);
    p=start(REVIVE_HEROES,0,0);units[2].hero=units[2].dead=1;block_revive_x=1;
    CHECK(legacy_elephant_execute(&p,&n)==129 && p.applied==1 && !units[2].dead);

    printf("{\"ok\":%s,\"assertions\":%u,\"failed\":%u,\"x86_elephant_executed\":%s,\"game_attached\":false}\n",
        failures?"false":"true",assertions,failures,sizeof(void*)==4?"true":"false");
    return failures?1:0;
}
