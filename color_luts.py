"""Validate portable 3D .cube looks before a project uses them."""
import math
import shlex


def parse_cube(text):
    if len(text.encode('utf-8')) > 16 * 1024 * 1024:
        raise ValueError('LUT exceeds 16 MB')
    size = None
    minimum, maximum = [0., 0., 0.], [1., 1., 1.]
    values = []
    for line in text.splitlines():
        parts = shlex.split(line, comments=True)
        if not parts:
            continue
        key = parts[0]
        if key == 'TITLE':
            continue
        if key == 'LUT_3D_SIZE':
            if size is not None or len(parts) != 2:
                raise ValueError('Invalid LUT size declaration')
            size = int(parts[1])
            if not 2 <= size <= 65:
                raise ValueError('Supported LUT sizes are 2 through 65')
        elif key in ('DOMAIN_MIN', 'DOMAIN_MAX'):
            if len(parts) != 4:
                raise ValueError('LUT domain requires three values')
            domain = [float(x) for x in parts[1:]]
            if key == 'DOMAIN_MIN':
                minimum = domain
            else:
                maximum = domain
        else:
            if len(parts) != 3:
                raise ValueError('Expected an RGB LUT row')
            values.append([float(x) for x in parts])
            if len(values) > 65 ** 3:
                raise ValueError('Too many LUT rows')
    if size is None or len(values) != size ** 3:
        raise ValueError('LUT row count does not match its declared size')
    if not all(math.isfinite(x) for row in values + [minimum, maximum] for x in row):
        raise ValueError('LUT values must be finite')
    if any(a >= b for a, b in zip(minimum, maximum)):
        raise ValueError('LUT domain must have positive width')
    return {'size': size, 'minimum': minimum, 'maximum': maximum, 'values': values}
