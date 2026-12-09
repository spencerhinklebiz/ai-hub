"""Writes sample.lightkeyproj: a small, made-up Lightkey show in the same NSKeyedArchiver
binary-plist structure as a real one (fixtureProfiles, universes, personalities, capabilities),
for the importer's tests. Run: python3 test/fixtures/make_sample_lightkeyproj.py"""
import plistlib, os
from plistlib import UID

objs = ['$null']
classes = {}

def add(o):
    objs.append(o)
    return UID(len(objs) - 1)

def cls(name):
    if name not in classes:
        classes[name] = add({'$classname': name, '$classes': [name, 'NSObject']})
    return classes[name]

def arr(items):
    return add({'$class': cls('NSArray'), 'NS.objects': list(items)})

def s(x):
    return add(x)

def uuid(n):
    return add({'$class': cls('NSUUID'), 'NS.uuidbytes': bytes([n] * 16)})

def setting(lo, hi, params):
    keys = [s(k) for k in params]
    vals = [s(v) if isinstance(v, str) else v for v in params.values()]
    p = add({'$class': cls('NSDictionary'), 'NS.keys': keys, 'NS.objects': vals})
    rng = add({'$class': cls('_NSKeyedCoderOldStyleArray'), 'NS.count': 2, 'NS.size': 1, 'NS.type': 67, '$0': lo, '$1': hi})
    return add({'$class': cls('LXSetting'), '$0': rng, 'params': p})

def cap(kind, ch, settings, name=None):
    return add({'$class': cls('LX%sCapability' % kind), 'channel': ch, 'condition': UID(0), 'beamIndexes': UID(0),
                'customName': s(name) if name else UID(0), 'settings': arr(settings)})

def personality(footprint, caps):
    return add({'$class': cls('LXPersonality'), 'footprint': footprint, 'customName': UID(0), 'capabilities': arr(caps)})

def profile(n, manu, model, pers, spread=0.0, pan=0.0, tilt=0.0):
    return add({'$class': cls('LXFixtureProfile'), 'UUID': uuid(n), 'manufacturer': s(manu), 'name': s(model),
                'personalities': arr(pers), 'beamSpread': spread, 'panRange': pan, 'tiltRange': tilt})

flood = profile(1, 'Acme', 'Flood', [personality(4, [
    cap('Intensity', 0, [setting(0, -1, {})]),
    cap('ColorComponent', 1, [setting(0, -1, {'componentName': 'Green'})]),
    cap('ColorComponent', 2, [setting(0, -1, {'componentName': 'Blue'})]),
    cap('ColorComponent', 3, [setting(0, -1, {'componentName': 'Red'})]),
])])
tube = profile(2, 'Acme', 'Tube', [personality(3, [
    cap('Intensity', 0, [setting(0, -1, {})]),
    cap('Custom', 1, [setting(0, -1, {'continuous': True})], 'Color'),
    cap('Custom', 2, [setting(0, -1, {'continuous': True})], 'Saturation'),
])])
mover = profile(3, 'Acme', 'Mover', [
    personality(2, [cap('Intensity', 0, [setting(0, -1, {})])]),
    personality(8, [
        cap('Pan', 0, [setting(0, -1, {})]), cap('PanFine', 1, [setting(0, -1, {})]),
        cap('Tilt', 2, [setting(0, -1, {})]), cap('TiltFine', 3, [setting(0, -1, {})]),
        cap('Intensity', 4, [setting(0, -1, {})]),
        cap('ShutterStrobe', 5, [setting(0, 31, {'mode': 0}), setting(32, 63, {'mode': 1}), setting(64, -1, {'mode': 2})]),
        cap('ColorComponent', 6, [setting(0, -1, {'componentName': 'Lime'})]),
        cap('Zoom', 7, [setting(0, -1, {'minAngle': 4, 'maxAngle': 28})]),
    ])], pan=540.0, tilt=200.0)

uni = add({'$class': cls('LXDMXUniverse'), 'index': 2, 'fixtures': UID(0)})
def fixture(name, addr, prof_n, pi):
    return add({'$class': cls('LXDMXFixture'), 'shortName': s(name), 'address': addr, 'personalityIndex': pi,
                'fixtureProfileUUID': uuid(prof_n), 'universe': uni})
fx = [fixture('FL1', 9, 1, 0), fixture('FL2', 13, 1, 0), fixture('4TB1', 99, 2, 0), fixture('8TB1', 102, 2, 0), fixture('MH1', 199, 3, 1)]
objs[uni.data]['fixtures'] = arr(fx)

top = {'fixtureProfiles': arr([flood, tube, mover]), 'universes': arr([uni]), 'stages': arr([])}
data = {'$version': 100000, '$archiver': 'NSKeyedArchiver', '$top': top, '$objects': objs}
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sample.lightkeyproj')
with open(out, 'wb') as f:
    plistlib.dump(data, f, fmt=plistlib.FMT_BINARY)
print(out)
