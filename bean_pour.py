"""Shaded surface and falling stream calibrated to the 1440 x 1920 cup plate."""
import math
from functools import lru_cache

from engine import cv2 as cv, np


def ramp(value):
    a = np.clip(value, 0, 1)
    return a * a * (3 - 2 * a)


@lru_cache(1)
def geometry():
    y, x = np.mgrid[700:1310, 515:1220].astype(np.float32)
    # Trace the two contours independently. The jet narrows as it falls.
    heights = [700, 750, 800, 850, 900, 950, 1000, 1050, 1100, 1150, 1200, 1230]
    left = np.interp(y, heights, [934, 917, 902, 888, 875, 863, 852, 842, 832, 821, 811, 806])
    right = np.interp(y, heights, [1074, 1032, 1003, 981, 961, 945, 929, 915, 903, 891, 880, 874])
    u = ((2*x - left - right) / (right - left)).astype(np.float32)
    d = (y - 700) / 530
    jet = ramp((1.30 - np.abs(u)) * 2.8) * ramp((y-700)/85) * ramp((1258-y)/32)
    # Screen-space occlusion by the near porcelain rim, including its tilt.
    near = np.interp(x, [515, 555, 600, 650, 720, 790, 865, 945, 1040, 1105, 1175, 1220],
                     [1160, 1210, 1236, 1255, 1275, 1289, 1297, 1295, 1284, 1261, 1226, 1170])
    far = 1206 - 153*np.sqrt(np.maximum(0, 1-((x-870)/350)**2))
    pool = (ramp((near.astype(np.float32)-y)/16) * ramp((y-far)/27)
            * ramp((345-np.abs(x-870))/28) * (1-jet))
    return x, y, pool, jet, u, d


def liquid(src, t):
    x, y, pool, jet, u, d = geometry()
    # Advection time on an accelerating centerline. Ridges and highlights
    # travel with the liquid. Only the free edge can move against the cup.
    transit = .83*d - .23*d*d - t
    a = np.sin(13*transit + 2*u + .6*np.sin(9*transit))
    b = np.sin(25*transit - 3*u + .8*np.cos(11*transit))
    sway = 3.6*np.sin(3.1*transit) + 1.25*np.sin(5.7*transit+.8)
    edge = sway + .96*u*a + .77*b
    glint = np.exp(-((u+.51-.095*a-.045*b)/.115)**2)
    stream_light = (4.1*a + 2.3*b + 16*glint) * jet

    # Project the circular impact into the oblique plane of the drink.
    lift = min(t, 3.2)*3.8
    dx = x - (840 + 3.6*math.sin(3.1*(.60-t)) + .19*lift)
    dy = (y - 1230 + lift)*2.78
    radius = np.sqrt(dx*dx + dy*dy + 36)
    phase = radius + 4*np.sin(dx*.029+dy*.021-3.8*t) + 3*np.sin(.044*dy+2.2*t)
    envelope = 1 / (1 + (radius/177)**2)
    # Superpose three different wavelengths. Slopes, rather than height,
    # control specular response under the large window at camera right.
    h1 = phase*.067 - 13.1*t
    h2 = phase*.114 - 17.4*t + .012*dx
    h3 = phase*.201 - 22.5*t - .026*dy
    height = (2.45*np.sin(h1)+1.12*np.sin(h2)+.49*np.sin(h3))*envelope
    slope = (.16*np.cos(h1)+.13*np.cos(h2)+.098*np.cos(h3))*envelope
    normal = slope*(.74*dx-.66*dy)/radius
    specular = 32*np.exp(-((normal-.195)/.058)**2)
    shine = (specular+normal*36) * pool
    # The impact displaces foam outward while the rim occludes the rise.
    radial = (slope*20 - 5.0*t*ramp(radius/95))*envelope
    sx = x + pool*radial*dx/radius - jet*edge
    sy = y + pool*(lift+height+radial*dy/(2.78*radius)) + jet*(.85*a+.6*b+lift*ramp((y-1190)/38))
    patch = cv.remap(src, sx, sy, cv.INTER_LINEAR)
    light = stream_light + shine
    result = src.copy()
    result[700:1310, 515:1220] = cv.add(patch, cv.merge([light]*3), dtype=cv.CV_8U)
    return result
