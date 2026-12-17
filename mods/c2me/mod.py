"""Prioritize nearby chunk work; only the main thread may publish generated blocks."""

from game.world import gen_worker


class Scheduler:
    workers=2
    lookahead=3

    @staticmethod
    def prioritize(origins,center,radius):
        def rank(p):
            dx,dz=abs(p[0]-center[0]),abs(p[1]-center[1]); d2=dx*dx+dz*dz
            return d2>radius*radius,max(dx,dz),d2,p
        return sorted(origins,key=rank)

    def prefetch(self,world):
        tasks=world._prefetch
        for pos,future in list(tasks.items()):
            if pos not in world.queued_chunks and (future.cancel() or future.done()): del tasks[pos]
        cx,cz=world._last_queue_center
        for p in world.queue:
            if len(tasks)>=self.lookahead or (p[0]-cx)**2+(p[1]-cz)**2>world.BACKGROUND_GENERATION_RADIUS**2: break
            if p not in tasks: tasks[p]=world._executor.submit(gen_worker.worker_generate,p)


def pre_init(api):
    policy=Scheduler(); api.get_service('fabric-api')().install('chunk_scheduler',policy)
