"""Build the original Mel model as a glTF binary with meter units."""

import json
import math
import struct
from collections import defaultdict
from pathlib import Path


SCALE = 0.27
parts = defaultdict(lambda: ([], [], []))
palette = {
    'fur': 'fff6e4', 'cream': 'f0d7af', 'blush': 'dfa39d', 'nose': '995d62',
    'sage': '849b78', 'pupil': '28372f', 'shine': 'ffffff',
    'whisker': '8c786b', 'collar': '719384', 'bell': 'eac07c',
}


def unit(vector):
    length = math.sqrt(sum(value * value for value in vector))
    return tuple(value / length for value in vector)


def surface(group, color, rings, slices, sample):
    positions, normals, indices = parts[group, color]
    offset = len(positions)
    for row in range(rings + 1):
        for column in range(slices + 1):
            position, normal = sample(row / rings, 2 * math.pi * column / slices)
            positions.append(tuple(SCALE * value for value in position))
            normals.append(normal)
    for row in range(rings):
        for column in range(slices):
            a = offset + row * (slices + 1) + column
            b = a + slices + 1
            indices.extend((a, b, a + 1, b, b + 1, a + 1))


def ball(group, color, center, radii, tilt=0, rings=12, slices=20):
    cosine, sine = math.cos(tilt), math.sin(tilt)

    def rotate(vector):
        x, y, z = vector
        return (cosine * x - sine * y, sine * x + cosine * y, z)

    def sample(fraction, angle):
        polar = math.pi * fraction
        vector = (math.sin(polar) * math.cos(angle), math.cos(polar), -math.sin(polar) * math.sin(angle))
        local = rotate(tuple(value * radius for value, radius in zip(vector, radii)))
        normal = rotate(unit(tuple(value / radius for value, radius in zip(vector, radii))))
        return tuple(origin + delta for origin, delta in zip(center, local)), normal

    surface(group, color, rings, slices, sample)


def tube(group, color, points, slices=12):
    def sample(fraction, angle):
        index = round(fraction * (len(points) - 1))
        x, y, z, radius = points[index]
        before, after = points[max(index - 1, 0)], points[min(index + 1, len(points) - 1)]
        dx, dy, dz = unit(tuple(a - b for a, b in zip(after[:3], before[:3])))
        ux, uy, uz = unit((dy, -dx, 0)) if abs(dz) < 0.98 else (1, 0, 0)
        vx, vy, vz = (dy * uz - dz * uy, dz * ux - dx * uz, dx * uy - dy * ux)
        normal = tuple(math.cos(angle) * u + math.sin(angle) * v for u, v in zip((ux, uy, uz), (vx, vy, vz)))
        return (x + radius * normal[0], y + radius * normal[1], z + radius * normal[2]), normal

    surface(group, color, len(points) - 1, slices, sample)


ball('body', 'fur', (0, .49, -.06), (.445, .49, .385))
ball('body', 'fur', (0, .73, .10), (.315, .37, .315))
for side in (-1, 1):
    ball('body', 'fur', (.36 * side, .27, -.06), (.25, .25, .32), -.18 * side)
    ball('body', 'fur', (.37 * side, .11, .07), (.23, .105, .27))
    group = 'paw' if side == 1 else 'body'
    ball(group, 'fur', (.19 * side, .25, .31), (.137, .24, .145), -.08 * side)
    ball(group, 'fur', (.21 * side, .105, .41), (.119, .086, .155))
    for offset in (-.055, .055):
        ball(group, 'cream', (.21 * side + offset, .095, .57), (.011, .027, .011), rings=6, slices=8)

tube('tail', 'fur', [
    (.32, .26, -.30, .13), (.48, .19, -.29, .126), (.63, .14, -.19, .113),
    (.77, .16, -.06, .103), (.85, .24, .06, .095), (.88, .35, .12, .087),
    (.84, .44, .16, .074), (.77, .47, .18, .055), (.73, .45, .18, .015),
])
ball('tail', 'cream', (.744, .456, .181), (.047, .050, .052), rings=8, slices=12)
ball('head', 'fur', (0, 1.12, .13), (.49, .365, .41))
for side in (-1, 1):
    color = 'cream' if side == -1 else 'fur'
    tube('head', color, [
        (.37 * side, 1.30, .10, .164), (.40 * side, 1.45, .10, .145),
        (.425 * side, 1.57, .087, .098), (.46 * side, 1.68, .075, .053),
        (.477 * side, 1.73, .073, .014),
    ], 20)
    ball('head', 'blush', (.425 * side, 1.54, .192), (.079, .137, .042), -.27 * side)
    ball('head', 'fur', (.14 * side, 1.003, .499), (.16, .115, .105))
    ball('eyes', 'pupil', (.204 * side, 1.178, .508), (.088, .073, .045), -.08 * side)
    ball('eyes', 'sage', (.204 * side, 1.172, .544), (.073, .061, .028), -.08 * side)
    ball('eyes', 'pupil', (.202 * side, 1.176, .568), (.024, .053, .018))
    ball('eyes', 'shine', (.202 * side - .024, 1.209, .580), (.012, .012, .008))
    for shift, length in ((.030, .24), (.008, .29), (-.019, .23)):
        tube('head', 'whisker', [
            (.38 * side, .993 + shift, .455, .0036),
            (.50 * side, .994 + shift * 1.5, .467, .0028),
            ((.38 + length) * side, .995 + shift * 2, .46, .002),
        ], 6)
    tube('head', 'nose', [(0, .992, .596, .011), (.04 * side, .968, .590, .010),
                         (.073 * side, .970, .581, .006)], 8)
ball('head', 'nose', (0, 1.033, .596), (.054, .036, .033), rings=8, slices=16)
tube('head', 'nose', [(0, 1.023, .619, .009), (0, .992, .600, .010)], 8)


def linear(color):
    channels = [int(color[i:i+2], 16) / 255 for i in (0, 2, 4)]
    return [channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4
            for channel in channels] + [1]


def export(path):
    binary = bytearray()
    model = {
        'asset': {'version': '2.0', 'generator': 'Cleaner Mel'},
        'scene': 0, 'scenes': [{'nodes': []}],
        'nodes': [], 'meshes': [], 'bufferViews': [], 'accessors': [],
        'materials': [{'name': name, 'doubleSided': True, 'pbrMetallicRoughness': {
            'baseColorFactor': linear(color), 'metallicFactor': 0, 'roughnessFactor': .82,
        }} for name, color in palette.items()],
    }

    def accessor(data, fmt, kind, component, target):
        while len(binary) % 4:
            binary.append(0)
        start = len(binary)
        for value in data:
            binary.extend(struct.pack('<' + fmt, *(value if isinstance(value, tuple) else (value,))))
        view = len(model['bufferViews'])
        model['bufferViews'].append({'buffer': 0, 'byteOffset': start, 'byteLength': len(binary) - start, 'target': target})
        entry = {'bufferView': view, 'componentType': component, 'count': len(data), 'type': kind}
        if target == 34962 and kind == 'VEC3':
            entry['min'] = [min(column) for column in zip(*data)]
            entry['max'] = [max(column) for column in zip(*data)]
        model['accessors'].append(entry)
        return len(model['accessors']) - 1

    for group in dict.fromkeys(group for group, _ in parts):
        mesh = {'name': group, 'primitives': []}
        for (part, color), (positions, normals, indices) in parts.items():
            if part != group:
                continue
            mesh['primitives'].append({
                'attributes': {'POSITION': accessor(positions, '3f', 'VEC3', 5126, 34962),
                               'NORMAL': accessor(normals, '3f', 'VEC3', 5126, 34962)},
                'indices': accessor(indices, 'H', 'SCALAR', 5123, 34963),
                'material': list(palette).index(color),
            })
        model['nodes'].append({'name': group, 'mesh': len(model['meshes'])})
        model['scenes'][0]['nodes'].append(len(model['nodes']) - 1)
        model['meshes'].append(mesh)
    binary.extend(b'\0' * (-len(binary) % 4))
    model['buffers'] = [{'byteLength': len(binary)}]
    metadata = json.dumps(model, separators=(',', ':')).encode()
    metadata += b' ' * (-len(metadata) % 4)
    path.write_bytes(struct.pack('<4sII', b'glTF', 2, len(metadata) + len(binary) + 28)
                     + struct.pack('<I4s', len(metadata), b'JSON') + metadata
                     + struct.pack('<I4s', len(binary), b'BIN\0') + binary)
    print(f'{path.name}: {path.stat().st_size:,} bytes')


if __name__ == '__main__':
    export(Path(__file__).resolve().parents[1] / 'public' / 'mel.glb')
