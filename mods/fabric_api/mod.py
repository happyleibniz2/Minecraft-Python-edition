"""The native counterparts of the Fabric callbacks used by the bundled ports."""


class Fabric:
    EVENTS = {'end_client_tick':'client_tick','world_render':'render_world',
              'hud_render':'render_hud','container_render':'render_container',
              'key_pressed':'game_key','container_key':'container_key',
              'save':'world_save','load':'world_load','reset':'world_reset'}

    def __init__(self,api): self.api=api

    def listen(self,name,callback,**options):
        return self.api.subscribe(self.EVENTS[name],callback,**options)

    def block(self,name,textures,layer='solid'):
        self.api.register_block(name,textures,layer)

    def install(self,name,value):
        # Scene-scoped extensions are visible to world generators created
        # before OR after mod initialization. Release only our own binding.
        self.api.register_world_component(name,value)


def pre_init(api):
    bridge=Fabric(api); api.provide_service(lambda:bridge)
