from mods.mtr.transit import Transit


def pre_init(api):
    transit = Transit()
    api.provide_service(transit.install)
    api.subscribe('block_state_removed', transit.support_removed)
    transit.install(api, 'mtr')
    for event in ('game_key','game_scroll','item_used','player_movement','client_tick',
                  'render_world','render_hud','world_save','world_load','world_reset'):
        api.subscribe(event, getattr(transit,event))
    api.on_unload(transit.close)
