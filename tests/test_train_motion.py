"""CPU oracles for the train controller, timetable, pose and authored door clocks."""

import math
import unittest

from mods.mtr.doors import PartMotion
from mods.mtr.network import DWELL, Network


def build(points, limits, stations=None, motion=None):
    net=Network()
    stations=set(stations or (0,len(points)-1))
    for i,p in enumerate(points): net.node(p,str(i) if i in stations else '')
    for a,b,limit in zip(points,points[1:],limits): net.connect(a,b,'default_3d',limit)
    ident=net.dispatch(points[0],points[-1],'train',{'motion':motion or {},'length':18})
    return net,net.cars[ident]


class TrainMotionTests(unittest.TestCase):
    def test_triangular_stop_has_independent_analytic_arrival_and_no_overshoot(self):
        a,b=(0,0,0),(0,0,25)
        _,c=build([a,b],[80],motion={'acceleration':1,'braking':1})
        # 25 m in 10 s: 5 s accelerating to 5 m/s, 5 s braking.
        self.assertAlmostEqual(c.eta(b),20.)
        c.advance(DWELL+2); self.assertAlmostEqual(c.speed,2); self.assertAlmostEqual(c.travelled,2)
        c.advance(3); self.assertAlmostEqual(c.travelled,12.5);self.assertAlmostEqual(c.speed,5.)
        c.advance(4);self.assertAlmostEqual(c.speed,1.);self.assertAlmostEqual(c.eta(b),1.)
        c.advance(1.25);self.assertEqual(c.path[c.index],b);self.assertEqual(c.direction,-1)
        self.assertEqual(c.speed,0.);self.assertEqual(c.pose()[0],(0.,.55,25.));self.assertAlmostEqual(c.dwell,9.75)

    def test_lower_link_limit_anticipated_before_waypoint_then_cruise(self):
        a,w,b=(0,0,0),(0,0,180),(0,0,255)
        net,c=build([a,w,b],[72,18],motion={'maxSpeedKmh':54,'acceleration':2,'braking':2})
        c.advance(DWELL+8);self.assertEqual(c.motion,'Cruising');self.assertAlmostEqual(c.speed,15.)
        # First slow link begins at 180 m. Braking 15 -> 5 needs 50 m.
        c.advance((131-c.travelled)/15);self.assertEqual(c.motion,'Braking');self.assertGreater(c.speed,5.)
        c.advance(c.eta(w)+.0001);self.assertEqual(c.index,1);self.assertAlmostEqual(c.speed,5.);self.assertEqual(c.dwell,0.)
        with self.assertRaises(ValueError): net.connect(w,b,'default_3d',80)
        with self.assertRaises(ValueError): net.connect(w,b,'default_3d',math.nan)

    def test_multiple_stations_grade_and_frame_partitioning(self):
        pts=[(0,0,0),(0,0,10),(0,2,35),(0,2,60)]
        n,c=build(pts,[40,55,80],[0,2,3]); other=Network.load(n.save()).cars[1]
        c.advance(c.eta(pts[2])+.125);self.assertEqual(c.index,2);self.assertEqual(c.speed,0.)
        self.assertAlmostEqual(c.dwell,9.875); self.assertGreater(c.eta(pts[3]),9.875)
        c.advance(c.eta(pts[3])+.25);self.assertEqual(c.index,3)
        c.advance(c.eta(pts[0]));self.assertEqual(c.index,0);self.assertAlmostEqual(c.dwell,DWELL)
        c.advance(37.88)
        for dt in [.011,.023,.004,.062]*378+[.08]: other.advance(dt)
        self.assertEqual(c.index,other.index);self.assertEqual(c.direction,other.direction)
        self.assertAlmostEqual(c.elapsed,other.elapsed,places=8);self.assertAlmostEqual(c.dwell,other.dwell,places=8)
        self.assertGreater(c.plan.legs[2,-1].traction,c.plan.legs[1,1].traction)
        self.assertLess(c.plan.legs[2,-1].brake,c.plan.legs[1,1].brake)

    def test_bogie_heading_continuity_bank_and_consistent_reversal(self):
        pts=[(0,0,0),(0,0,30),(30,2,30)]
        _,c=build(pts,[60,60]);c.advance(c.eta(pts[1])-.01)
        _,yaw0,pitch0,roll=c.body_pose(); v=c.speed
        c.advance(.02);_,yaw1,pitch1,_=c.body_pose()
        self.assertTrue(40<yaw0<50);self.assertLess(abs(yaw0-yaw1),2.)
        self.assertTrue(0<pitch0<4);self.assertTrue(0<abs(roll)<=4);self.assertAlmostEqual(c.speed,v,delta=.1)
        c.advance(c.eta(pts[-1])-.001); before=c.body_pose();c.advance(.002);after=c.body_pose()
        self.assertEqual(c.direction,-1);self.assertAlmostEqual(before[1],after[1]);self.assertEqual(after[3],0.)

    def test_recover_v1_track_distance_and_continue_identically_after_v2_save(self):
        a,b=(0,0,0),(100,0,0)
        old={'version':1,'nodes':[(a,'A'),(b,'B')],'links':[(a,b,'rail')],
             'cars':[(4,dict(stock='old',path=(a,b),index=1,direction=-1,travelled=32.,dwell=0.,speed=8.))]}
        net=Network.load(old); c=net.cars[4]
        self.assertAlmostEqual(c.travelled,32.);self.assertAlmostEqual(c.pose()[0][0],68.);self.assertGreater(c.speed,0.)
        c.advance(c.eta(a)-1);self.assertEqual(c.motion,'Braking'); d=Network.load(net.save()).cars[4]
        for dt in (.3,.9,1.8,4.,1.3,1.):
            c.advance(dt);d.advance(dt);self.assertEqual(c.body_pose(),d.body_pose());self.assertEqual(c.door_state,d.door_state)

    def test_door_interlock_timed_windows_and_asymmetric_plug_motion(self):
        _,c=build([(0,0,0),(40,0,0)],[60]);rule=PartMotion.from_part(dict(doorAnimationType='PLUG_SLOW',
                doorXMultiplier=2,doorZMultiplier=-16,renderFromOpeningDoorTime=100,renderUntilOpeningDoorTime=500),1)
        c.advance(1.32);value,opening,state=c.door_state
        self.assertAlmostEqual(value,.1);self.assertTrue(opening);self.assertEqual(state,'Opening');self.assertFalse(c.doors_open)
        self.assertTrue(rule.visible(value,opening,False)); x,_,z=rule.offset(value,opening)
        self.assertAlmostEqual(x,2.05/16);self.assertTrue(-.1<z<0.)
        mirror=PartMotion.from_part(dict(doorAnimationType='PLUG_SLOW',doorXMultiplier=2,doorZMultiplier=-16),-1)
        self.assertAlmostEqual(mirror.offset(value,True)[0],-2.05/16)
        c.advance(3);self.assertEqual(c.door_state,(1.,True,'Open'));self.assertTrue(c.doors_open)
        self.assertFalse(rule.visible(1.,True,False));self.assertEqual(rule.offset(1.,True)[2],-1.)
        c.advance(2.28);value,opening,state=c.door_state;self.assertAlmostEqual(value,.75)
        self.assertFalse(opening);self.assertEqual(state,'Closing');self.assertFalse(c.doors_open);self.assertEqual(c.speed,0)
        self.assertAlmostEqual(rule.offset(value,opening)[2],-9/16)
        c.advance(3.4);self.assertEqual(c.door_state[0],0.);self.assertEqual(c.speed,0.)
