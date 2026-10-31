"""The template: the base-game song a custom song is cloned from (its orchestra, musician animations, cue sections,
camera and sound setup). Reading it from the game files, what the generator needs from it, and which one to pick."""
import struct
from collections import Counter

from . import chart, detect
from .uasset import Package, export_props, floats_of, int_of, items, name_of, names_of

DEFAULT_TEMPLATE = 'Dvorak_FromTheNewWorld'
CHOIR_TEMPLATE = 'Prokofiev_BattleIce'  # full orchestra + three choir groups
# Cue sections of base-game songs that make good templates (from the game data); the template is picked by which
# of these sections the instrument detection hears. First entry wins ties.
TEMPLATE_CUES = {
    'Dvorak_FromTheNewWorld': 'Bassoon Brass Cello Clarinette Cymbals DoubleBass Flute FrenchHorn Oboe Strings Timpani '
                              'Trombone Trumpet Viola Violin1 Violin2 Violins Woodwinds',
    'Verdi_DiesIrae': 'Choir_Tutti Bassoon Brass Clarinette DoubleBass Flute FrenchHorn Oboe Picolo Strings Timpani '
                      'Trombone Trumpet Violin2 Woodwinds',
    'Prokofiev_BattleIce': 'Choir_Tutti BassDrum Brass Cymbals Flute FrenchHorn Oboe Percussions Picolo Saxophone SnareDrum '
                           'Trumpet Tuba Viola Violin1 Violin2 Violins Woodwinds',
    'Orff_CarminaBurana_PlangoVulnera': 'Choir_Tutti Bassoon Cymbals Percussions Piano Trumpet',
    'SaintSaens_DanseMacabre': 'Bassoon Brass Cello Clarinette Cymbals DoubleBass Flute FrenchHorn Harp Oboe Percussions '
                               'Picolo Strings Timpani Trombone Trumpet Viola Violin1 Violin2 ViolinSolo Violins Woodwinds Xylophone',
    'Tchaikovski_SwanLake': 'Bassoon Brass Cello DoubleBass Flute FrenchHorn Harp Oboe Strings Trombone Trumpet Tuba '
                            'Viola Violin1 Violins Winds',
    'Prima_SingSingSing': 'Brass Clarinette Drum Piano Saxophone Trombone Trumpet Winds',
    'DukeEllington_Caravan': 'Brass DoubleBass Drum Piano Saxophone Trombone Trumpet',
    'Vivaldi_Winter': 'Cello DoubleBass Harpsichord Strings Viola Violin1 Violin2 ViolinSolo Violins',
}


def load_template(reader, T):
    """Pak paths of a base-game song (folder + menu preview) and its parsed packages {path without extension: Package}."""
    paths = sorted(k for k in reader.files if k.startswith(f'Maestro/Content/Scores/{T}/')
                   or k.startswith(f'Maestro/Content/Scores/AllTracks_Preview/PREVIEW_{T}.'))
    if not any(k.endswith(f'/DA_Track_{T}.uasset') for k in paths):
        raise SystemExit(f'template "{T}" not found in the game files (run "templates" to list them)')
    return paths, {k[:-7]: Package(reader.read(k), reader.read(k[:-7] + '.uexp')) for k in paths if k.endswith('.uasset')}


def template_info(pkgs):
    """What the generator needs from the template: section names, anchors, dynamics musicians, camera, beat grid."""
    info = dict(cue_names=Counter(), camera=set(), grids={}, main_wave=None)
    protos = {}
    anchors_used = {False: Counter(), True: Counter()}  # VR / flat-screen charts use different anchor names
    section_anchor = {False: {}, True: {}}
    for path, pkg in pkgs.items():
        for i in range(len(pkg.exports)):
            cls = pkg.export_class(i)
            if cls == 'SoundWave' and '/ScoreSoundAsset/' in path and '/FailMode' not in path:
                info['main_wave'] = (pkg, i)
            if cls != 'ScoreAsset': continue
            props, _ = export_props(pkg, i)
            flat = '/FlatScreen/' in path
            anchors = [(int_of(it, 'BeatIndexBegin'), name_of(pkg, it, 'Instrument')) for it in items(pkg, props, 'ScoreInstruments')]
            for _, a in anchors: anchors_used[flat][a] += 1
            for it in items(pkg, props, 'ScoreCues'):
                name, j = name_of(pkg, it, 'Instrument'), int_of(it, 'BeatIndex')
                info['cue_names'][name] += 1
                active = [a for b, a in anchors if b <= j]  # anchor in effect when the template cues this section
                if active: section_anchor[flat].setdefault(name, Counter())[active[-1]] += 1
            for it in items(pkg, props, 'CameraAnchorOverrides'): info['camera'].add(int_of(it, 'AnchorIndex'))
            cuts = []
            for it in items(pkg, props, 'ScoreDynamics'):
                typ = name_of(pkg, it, 'DynamicsType').split('::')[-1]
                protos.setdefault(typ, Counter())[(name_of(pkg, it, 'Instrument'), names_of(pkg, it, 'MusicianIds'))] += 1
                if typ == 'Cut': cuts.append(int_of(it, 'BeatIndexBegin'))
            grid = floats_of(props, 'Beats')
            info['grids'][path] = (list(grid), max(cuts) if cuts else len(grid) - 1)
    expert = [p for p in info['grids'] if p.endswith('_Expert') and '/FlatScreen/' not in p]
    info['grid'], info['cut'] = info['grids'][(expert or sorted(info['grids']))[0]]
    everything = sum(protos.values(), Counter())  # for dynamics types the template never uses
    info['dyn'] = {t: (protos.get(t) or everything).most_common(1)[0][0]
                   for t in ('Crescendo', 'Decrescendo', 'Sustain', 'Contain', 'Cut')} if everything else {}
    for flat, key in ((False, ''), (True, 'flat_')):
        used = anchors_used[flat]
        info[key + 'anchor'] = 'Score_400_90' if 'Score_400_90' in used else (used.most_common(1) or [('Score_400_90', 0)])[0][0]
        info[key + 'section_anchor'] = {name: c.most_common(1)[0][0] for name, c in section_anchor[flat].items()}
    info['camera'] = sorted(info['camera'])
    # Choirs are only cued where the song says a choir sings, never guessed from the register.
    choir = sorted(n for n in info['cue_names'] if n.startswith('Choir'))
    info['choir_cue'] = 'Choir_Tutti' if 'Choir_Tutti' in choir else (choir or [None])[0]
    info['cue_names'] = Counter({n: c for n, c in info['cue_names'].items() if not n.startswith('Choir')})
    return info


def wave_ogg(pkg, i):
    """The Ogg stream inside a cooked SoundWave export (e.g. template_info's main_wave)."""
    d = pkg.exports[i]['data']
    j = d.find(b'OggS')
    return d[j:j + struct.unpack_from('<i', d, j - 16)[0]]


def choose_template(det, choir):
    """The template whose cue sections cover most of what the detection hears (time share per family). Songs with a
    choir always get a choir template and others never do: the choir would be missing or sit silent on stage."""
    if not det: return CHOIR_TEMPLATE if choir else DEFAULT_TEMPLATE
    heard = detect.heard(det)
    families = lambda T: {chart.FAMILY_OF.get(n) for n in TEMPLATE_CUES[T].split()}
    return max((T for T in TEMPLATE_CUES if ('choir' in families(T)) == bool(choir)),
               key=lambda T: sum(p for f, p in heard.items() if f in families(T) and f != 'choir'))
