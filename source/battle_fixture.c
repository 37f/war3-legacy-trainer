#include <math.h>
#include <stdio.h>
#include "legacy_protocol.h"
#include "legacy_cursor.h"

typedef struct { float hp, mp, x, y, footprint_x, footprint_y; unsigned player, hero, building, hidden, paused; } MockUnit;
static MockUnit units[8];
static unsigned cursor, changes, failed, checks, blocked, sampled_error, excessive, generations[8];
static unsigned building_adjustment, exact_writes;
#define CHECK(condition) do { ++checks; if (!(condition)) { ++failed; fprintf(stderr, "battle fixture line %d\n", __LINE__); } } while (0)

static uint32_t real_bits(float value) {
    union { float f; uint32_t i; } bits;
    bits.f = value;
    return bits.i;
}
static uint32_t player(int index) { return (uint32_t)index + 20; }
static int player_id(uint32_t handle) { return (int)handle - 20; }
static uintptr_t resolve(uint32_t handle) { return handle < 8 ? generations[handle] : 0; }
static uint32_t rawcode(uint32_t handle) { return 0x68666f6fu + units[handle].hero; }
static uint32_t owner(uint32_t handle) { return handle < 8 ? units[handle].player : 21; }
static uint32_t state(uint32_t handle, int which) {
    return real_bits(which == 0 ? units[handle].hp : which == 2 ? units[handle].mp : which == 1 ? 500.f : 200.f);
}
static void set_state(uint32_t handle, int which, float* value) {
    ++changes;
    if (which == 0) units[handle].hp = *value;
    if (which == 2) units[handle].mp = *value;
}
static unsigned char is_type(uint32_t handle, int which) { return which == 0 ? units[handle].hero : units[handle].building; }
static unsigned char hidden(uint32_t handle) { return units[handle].hidden; }
static unsigned char paused(uint32_t handle) { return units[handle].paused; }
static void pause_unit(uint32_t handle, int value) { ++changes; units[handle].paused = value; }
static void move_unit(uint32_t handle, float* x, float* y) {
    ++changes;
    CHECK(!units[handle].building);
    if(!blocked){units[handle].x=roundf(*x);units[handle].y=roundf(*y);}
}
static int move_building(uint32_t handle,float x,float y) {
    MockUnit* unit=&units[handle];
    CHECK(unit->building);
    ++changes;
    float adjustment=building_adjustment==1?32:0;
    if(building_adjustment==3 || (building_adjustment==2 && x==400))adjustment=128;
    unit->x=unit->footprint_x=x+adjustment;
    unit->y=unit->footprint_y=y;
    return 0;
}
static void exact_x(uint32_t handle,float* x){++exact_writes;if(!blocked)units[handle].x=*x;}
static void exact_y(uint32_t handle,float* y){++exact_writes;if(!blocked)units[handle].y=*y;}
static uint32_t unit_x(uint32_t handle) { return real_bits(units[handle].x); }
static uint32_t unit_y(uint32_t handle) { return real_bits(units[handle].y); }
static int read_mouse(Packet* p,float* x,float* y){*x=250.125f;*y=-400.75f;return sampled_error;}
static uint32_t create_group(void) { cursor = 1; return 1; }
static void destroy_group(uint32_t g) {}
static void enum_units(uint32_t g, uint32_t p, uint32_t f) { CHECK(p == 20 && f == 0); }
static uint32_t first_unit(uint32_t g) { return excessive ? cursor : cursor < 8 ? cursor : 0; }
static void remove_unit(uint32_t g, uint32_t handle) { CHECK(cursor == handle); ++cursor; }

static NativeFns natives = {
    .Player=player, .GetPlayerId=player_id, .ResolveUnit=resolve, .GetUnitTypeId=rawcode, .GetOwningPlayer=owner,
    .GetUnitState=state, .SetUnitState=set_state, .IsUnitType=is_type, .IsUnitHidden=hidden, .IsUnitPaused=paused,
    .PauseUnit=pause_unit, .SetUnitPosition=move_unit, .GetUnitX=unit_x, .GetUnitY=unit_y,
    .ReadMouseWorld=read_mouse, .SetUnitX=exact_x, .SetUnitY=exact_y, .CreateGroup=create_group,
    .DestroyGroup=destroy_group, .GroupEnumUnitsOfPlayer=enum_units, .FirstOfGroup=first_unit, .GroupRemoveUnit=remove_unit,
    .PlaceBuilding=move_building
};

static void select_unit(Packet* p, unsigned handle) {
    unsigned i = p->unit_count++;
    p->expected_count = p->unit_count;
    p->units[i] = (UnitRow){.handle=handle,.type=rawcode(handle),.owner=player_id(owner(handle))};
    p->expected_units[i] = handle;
    p->expected_types[i] = rawcode(handle);
    p->expected_owners[i] = player_id(owner(handle));
}
static Packet command(unsigned action) {
    Packet p = {.action=action,.world=100,.expected_world=100,.nonce=37};
    select_unit(&p, 1);
    return p;
}
static int run(Packet* p) { return legacy_battle_execute(p, &natives); }

int main(void) {
    for (unsigned i=1; i<8; ++i) {
        units[i]=(MockUnit){.hp=100,.mp=50,.player=20};
        generations[i]=i;
    }
    units[1].hero=1;
    units[2].building=1;
    units[3].hidden=1;
    units[4].hp=0;
    units[5].player=21;
    units[6].paused=1;

    Packet p=command(TELEPORT);select_unit(&p,2);select_unit(&p,7);
    CHECK(run(&p)==0 && p.applied==3 && p.detail.x==250.125f && p.detail.y==-400.75f);
    CHECK(units[2].x==250.125f && units[2].y==-400.75f && units[7].x==250.125f && units[7].y==-400.75f);
    CHECK(units[2].footprint_x==units[2].x && units[2].footprint_y==units[2].y && exact_writes==4);
    p=(Packet){.action=TELEPORT,.world=100,.expected_world=100,.kind=1,.a=400,.b=600};select_unit(&p,2);
    building_adjustment=1;unsigned before_exact=exact_writes;
    CHECK(run(&p)==0 && p.applied==1 && p.warnings==16 && units[2].x==432 && p.actual_x==432);
    p.applied=0;p.warnings=0;
    CHECK(run(&p)==0 && p.applied==0 && p.warnings==16);
    building_adjustment=2;CHECK(run(&p)==134 && p.applied==0 && units[2].x==432 && exact_writes==before_exact);
    building_adjustment=3;CHECK(run(&p)==135 && p.applied==1 && exact_writes==before_exact);
    building_adjustment=0;p.applied=0;p.a=250;p.b=-400;
    CHECK(run(&p)==0 && p.applied==1 && units[2].x==250 && units[2].footprint_y==-400);
    units[3].building=units[4].building=1;
    p=(Packet){.action=TELEPORT,.world=100,.expected_world=100};select_unit(&p,3);select_unit(&p,4);
    CHECK(run(&p)==0 && p.applied==0 && units[3].x==0 && units[4].x==0);
    p=command(TELEPORT);p.kind=1;p.a=-50;p.b=125;
    CHECK(run(&p)==0 && units[1].x==-50.f && units[1].y==125.f);
    p=command(TELEPORT);p.kind=1;p.a=-2147483647-1;unsigned before=changes;
    CHECK(run(&p)==106 && changes==before);
    p=command(TELEPORT);p.expected_owners[0]=8;CHECK(run(&p)==105 && changes==before);
    p=command(TELEPORT);sampled_error=MOUSE_UNAVAILABLE;CHECK(run(&p)==MOUSE_UNAVAILABLE && changes==before);
    p=command(TELEPORT);sampled_error=MOUSE_INPUT_PENDING;CHECK(run(&p)==MOUSE_INPUT_PENDING && p.applied==0 && changes==before);
    sampled_error=0;
    p=command(TELEPORT);blocked=1;CHECK(run(&p)==129 && p.applied==1);blocked=0;

    p=command(ARMY_FILL);select_unit(&p,5);before=changes;
    CHECK(run(&p)==127 && changes==before);
    p=command(ARMY_FILL);p.kind=1;CHECK(run(&p)==0 && p.applied==1 && units[1].hp==500 && units[1].mp==200);
    p=command(ARMY_FILL);p.kind=2;CHECK(run(&p)==0 && p.applied==3 && units[2].hp==500 && units[7].hp==500);
    CHECK(units[3].hp==100 && units[4].hp==0 && units[5].hp==100);
    p=command(ARMY_FREEZE);CHECK(run(&p)==0 && p.applied==2 && units[1].paused && units[7].paused);
    CHECK(!units[2].paused && !units[3].paused && !units[4].paused && !units[5].paused && units[6].paused);
    p=command(ARMY_FREEZE);p.a=1;CHECK(run(&p)==0 && p.applied==1 && units[2].paused);
    ++generations[7];p=command(ARMY_RESTORE);
    CHECK(run(&p)==0 && p.applied==2 && p.warnings==8 && !units[1].paused && !units[2].paused && units[6].paused && units[7].paused);
    p=command(ARMY_RESTORE);CHECK(run(&p)==0 && p.applied==0);
    p=command(ARMY_FREEZE);p.kind=1;CHECK(run(&p)==0 && p.applied==1 && units[1].paused);
    p=command(ARMY_RESTORE);p.nonce++;CHECK(run(&p)==0 && p.applied==0 && units[1].paused);
    p=command(ARMY_FILL);excessive=1;before=changes;
    CHECK(run(&p)==130 && changes==before);
    const float viewport[]={.13f,0.f,.58f,.8f};
    const float game_point[]={.24125f,.251625f},next_point[]={.319375f,.417375f};
    CHECK(legacy_cursor_status(515,619,1706,1066,game_point,viewport)==CURSOR_CURRENT);
    CHECK(legacy_cursor_status(1435,949,1706,1066,game_point,viewport)==CURSOR_OUTSIDE);
    CHECK(legacy_cursor_status(519,619,1706,1066,game_point,viewport)==CURSOR_PENDING);
    CHECK(legacy_cursor_status(681,325,1706,1066,game_point,viewport)==CURSOR_PENDING);
    CHECK(legacy_cursor_status(1022,487,2560,1600,next_point,viewport)==CURSOR_CURRENT);
    const float hud_point[]={.67292f,.065854f},invalid_point[]={NAN,0};
    CHECK(legacy_cursor_status(1435,949,1706,1066,hud_point,viewport)==CURSOR_OUTSIDE);
    CHECK(legacy_cursor_status(515,619,1706,1066,invalid_point,viewport)==CURSOR_PENDING);
    CHECK(legacy_cursor_status(-1,300,1706,1066,game_point,viewport)==CURSOR_OUTSIDE);
    printf("{\"ok\":%s,\"assertions\":%u,\"failed\":%u}\n", failed?"false":"true",checks,failed);
    return failed?1:0;
}
