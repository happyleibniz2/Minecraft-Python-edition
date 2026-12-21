"""MTR door clock and authored door motion in model pixels.

Curves adapted from Minecraft Transit Railway's DoorAnimationType (Jonathan Ho,
MIT); model coordinates, signs and visibility windows follow getDoorOffset.
"""

from dataclasses import dataclass
import math

DOOR_TIME = 3.2
DWELL = 10.
OPEN_AT = 1.
CLOSE_AT = max(DWELL/2, DWELL-DOOR_TIME-1.)


def clock(dwell):
    elapsed=DWELL-dwell
    if elapsed < OPEN_AT or dwell<=0.: return 0.,False,'Closed'
    if elapsed < CLOSE_AT:
        value=min(1., (elapsed-OPEN_AT)/DOOR_TIME)
        return value,True,'Open' if value>=1. else 'Opening'
    value=max(0., 1.-(elapsed-CLOSE_AT)/DOOR_TIME)
    return value,False,'Closing' if value>0. else 'Closed'


def ease(a,b,start,end,t):
    if t<=start: return a
    if t>=end: return b
    return a+(b-a)*(.5-.5*math.cos(math.pi*(t-start)/(end-start)))


def slide(kind,m,t,opening):
    if kind=='CONSTANT': return m*min(1.,t/.5)
    if kind in ('PLUG_FAST','PLUG_SLOW_2','PLUG_SLOW_3'):
        span={'PLUG_FAST':.5,'PLUG_SLOW_2':.75,'PLUG_SLOW_3':1.}[kind]
        return ease(-m,m,-span,span,t)
    if kind=='PLUG_SLOW':
        if opening: return ease(0,m,.05,.5,t)
        return ease(0,2,.05,.3,t) if t<.3 else ease(2,m,.5,1.,t)
    if kind in ('BOUNCY_1','R179'):
        end=.6 if kind=='R179' else .5
        if opening: return ease(1-m,m-1,-.4,.4,t) if t<=.4 else ease(m-1,m-.5,.4,end,t)
        if t>.2: return ease(1,m-.5,.2,end,t)
        if kind=='R179': return ease(-1.5,1.5,-.4,.4,t)
        return ease(-1.5,1.5,-.1,.1,t) if t<=.1 else ease(1.5,1,.1,.2,t)
    if kind=='BOUNCY_2':
        if opening: return ease(.5-m,m-.5,-.4,.4,t) if t<=.4 else ease(m-.5,m,.4,.5,t)
        if t>.3: return ease(1,m,.3,.5,t)
        return ease(-3,3,-.1,.1,t) if t<=.1 else ease(3,1,.1,.3,t)
    if kind in ('MLR','R211'):
        if kind=='MLR' and not opening:
            if t>.25: return min((t-.25)*2*m+2.5,m)
            if t>.2: return ease(1.5,3.5,.2,.3,t)
            return min(1.,t/.1)*1.5
        return m*max(0.,min(1.,(t-.2)*2))
    if kind=='STANDARD_SLOW' and not opening:
        return ease(0,1,0,.1,t) if t<=.2 else ease(1,m,.2,.5,t)
    return ease(0,m,0,.5,t)


@dataclass(frozen=True)
class PartMotion:
    condition: str = 'NORMAL'
    kind: str = 'STANDARD'
    dx: float = 0.
    dz: float = 0.
    opening_window: tuple = (0,0)
    closing_window: tuple = (0,0)

    @classmethod
    def from_part(cls,part,sign):
        def window(which): return tuple(part.get(f'render{k}{which}DoorTime',0) for k in ('From','Until'))
        # MTR translates the part in car space before rotating flipped parts
        # by 180 degrees, so positionsFlipped reverses both door axes.
        return cls(part.get('condition','NORMAL'),part.get('doorAnimationType','STANDARD'),
                   sign*part.get('doorXMultiplier',0.),sign*part.get('doorZMultiplier',0.),window('Opening'),window('Closing'))

    def visible(self,value,opening,backwards):
        if self.condition not in ('NORMAL','ON_ROUTE_BACKWARDS' if backwards else 'ON_ROUTE_FORWARDS',
                                  'DOORS_OPENED' if value>0 else 'DOORS_CLOSED'): return False
        low,high=self.opening_window if opening else self.closing_window
        return (low==high==0) or min(low,high)<=value*3200<=max(low,high)

    def offset(self,value,opening):
        # The closed plug sits 0.05 pixels off its mounting plane, as in MTR.
        x=0.
        if self.dx and self.kind.startswith('PLUG_'):
            m=abs(self.dx)
            x=(ease(.05,m+.05,0,.1,value) if self.kind=='PLUG_SLOW' else min(1.,value*20)*m+.05)
        z=slide(self.kind,abs(self.dz),value,opening) if self.dz and value>0 else 0.
        return math.copysign(x,self.dx)/16,0.,math.copysign(z,self.dz)/16
