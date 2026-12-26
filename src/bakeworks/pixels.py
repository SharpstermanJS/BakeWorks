"""Numeric texture transport, derived from the executed Phase 1 proof."""
import struct
import zlib
from pathlib import Path
import numpy as np


def unit(v):
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-12)


def png(path, data):
    a = np.asarray(data)
    if a.shape[-1] == 1:
        a = np.repeat(a, 3, axis=-1)
    h, w, c = a.shape
    assert c in (3, 4)
    a = np.rint(np.clip(a[::-1], 0, 1) * 65535).astype('>u2')
    raw = b''.join(b'\0' + row.tobytes() for row in a)
    def chunk(tag, value):
        return struct.pack('>I', len(value)) + tag + value + struct.pack('>I', zlib.crc32(tag + value) & 0xffffffff)
    Path(path).write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 16, 6 if c == 4 else 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw, 4)) + chunk(b'IEND', b''))


def srgb(a):
    return np.where(a <= .0031308, a * 12.92, 1.055 * np.maximum(a, 0) ** (1/2.4) - .055)


def read_image(im):
    a = np.empty(im.size[0] * im.size[1] * 4, np.float32)
    im.pixels.foreach_get(a)
    return a.reshape(im.size[1], im.size[0], 4)[..., :3].copy()


def dilate(data, valid, margin, checkpoint=lambda: None):
    """Copy nearest edge texels into gutters. Never overwrite occupied texels."""
    a = data.copy()
    mask = valid.copy()
    for iteration in range(margin):
        checkpoint()
        old = mask.copy()
        for dy, dx in ((-1,0),(1,0),(0,-1),(0,1),(-1,-1),(-1,1),(1,-1),(1,1)):
            moved = np.roll(old, (dy,dx), (0,1))
            if dy < 0: moved[dy:] = False
            elif dy > 0: moved[:dy] = False
            if dx < 0: moved[:,dx:] = False
            elif dx > 0: moved[:,:dx] = False
            take = moved & ~mask
            a[take] = np.roll(a, (dy,dx), (0,1))[take]
            mask[take] = True
    return a


def raster(mesh, res, checkpoint=lambda: None, include_charts=False, face_labels=None):
    """Rasterize Blender loop tangent frames and source ownership in atlas space."""
    mesh.calc_loop_triangles()
    mesh.calc_tangents(uvmap='BakeWorksUV')
    frames = np.zeros((res,res,3,3),np.float32)
    owners = np.full((res,res),-1,np.int32)
    if include_charts:
        from .atlas import face_charts
        if face_labels is None:face_labels=face_charts(mesh,split_normals=True)
        charts=np.full((res,res),-1,np.int32)
    counts = np.zeros((res,res),np.uint16)
    uvdata = mesh.uv_layers['BakeWorksUV'].data
    ids = mesh.attributes['bw_source'].data
    degenerate = 0
    for index, tri in enumerate(mesh.loop_triangles):
        if index % 128 == 0: checkpoint()
        uv = np.array([uvdata[i].uv[:] for i in tri.loops],dtype=np.float32)
        matrix = np.stack((uv[1]-uv[0],uv[2]-uv[0]),-1)
        if abs(np.linalg.det(matrix)) < 1e-14:
            degenerate += 1
            continue
        low = np.maximum(np.floor(uv.min(0)*res-.5).astype(int),0)
        high = np.minimum(np.ceil(uv.max(0)*res-.5).astype(int),res-1)
        if np.any(high < low): continue
        yy,xx = np.mgrid[low[1]:high[1]+1,low[0]:high[0]+1]
        q = np.stack(((xx+.5)/res,(yy+.5)/res),-1)
        b12 = (q-uv[0]) @ np.linalg.inv(matrix).T
        bary = np.concatenate((1-b12.sum(-1,keepdims=True),b12),-1)
        hit = bary.min(-1) >= 0
        strict = bary.min(-1) > 1e-5
        counts[yy[strict],xx[strict]] += 1
        if not hit.any(): continue
        loops = [mesh.loops[i] for i in tri.loops]
        normal = unit(bary @ np.array([l.normal[:] for l in loops],np.float32))
        tangent = bary @ np.array([l.tangent[:] for l in loops],np.float32)
        tangent = unit(tangent-(tangent*normal).sum(-1,keepdims=True)*normal)
        sign = np.sign(bary @ np.array([l.bitangent_sign for l in loops],np.float32))
        bitangent = np.cross(normal,tangent)*sign[...,None]
        frames[yy[hit],xx[hit]] = np.stack((tangent,bitangent,normal),-1)[hit]
        owners[yy[hit],xx[hit]] = ids[tri.polygon_index].value
        if include_charts:charts[yy[hit],xx[hit]]=face_labels[tri.polygon_index]
    overlaps = int((counts>1).sum())
    if overlaps:
        raise RuntimeError(f'Atlas packing produced {overlaps} overlapping pixel centers. Increase resolution or reduce margin.')
    valid = owners>=0
    if not valid.any(): raise RuntimeError('No atlas texels were rasterized. Increase resolution.')
    result=(frames,owners,valid,{'overlapping_pixel_centers':overlaps,'degenerate_uv_triangles':degenerate,'occupied_pixels':int(valid.sum())})
    return result+(charts,) if include_charts else result


def compose_normal(base_world, moment, alpha):
    """Coverage replacement of complete normals; signed vectors, no RGB blend."""
    hit = alpha > 1e-6
    decal = np.zeros_like(base_world)
    decal[...,2] = 1
    decal[hit] = unit(moment[hit]/alpha[hit,None]*2-1)
    result = unit((1-alpha[...,None])*base_world + alpha[...,None]*decal)
    result[~hit] = base_world[~hit]
    return result


def copy_sample(data,destination,source,frames=None):
    for key,array in data.items():
        value=array[source]
        if key in ('normal_native','coat_normal_native') and frames is not None:
            world=np.einsum('...ij,...j->...i',frames[source],unit(value*2-1))
            value=unit(np.einsum('...ji,...j->...i',frames[destination],world))*.5+.5
        array[destination]=value


def edge_band(valid,charts):
    edge=np.zeros_like(valid)
    for dy,dx in ((-1,0),(1,0),(0,-1),(0,1)):
        other=np.roll(charts,(dy,dx),(0,1))
        if dy<0:other[dy:]=-1
        elif dy>0:other[:dy]=-1
        if dx<0:other[:,dx:]=-1
        elif dx>0:other[:,:dx]=-1
        edge|=valid&(other!=charts)
    return edge


def repair(data,covered,valid,owners,iterations=4,frames=None,eligible=None):
    """Repair bake subpixel edge misses within occupied UV islands only."""
    known=covered.copy()&valid
    for _ in range(iterations):
        if np.all(known[valid]):break
        old=known.copy()
        for dy,dx in ((-1,0),(1,0),(0,-1),(0,1)):
            candidates=np.roll(old,(dy,dx),(0,1))
            if dy<0:candidates[dy:]=False
            elif dy>0:candidates[:dy]=False
            if dx<0:candidates[:,dx:]=False
            elif dx>0:candidates[:,:dx]=False
            take=valid&~known&candidates&(owners==np.roll(owners,(dy,dx),(0,1)))
            if eligible is not None:take&=eligible
            y,x=np.nonzero(take)
            copy_sample(data,(y,x),(y-dy,x-dx),frames)
            known[take]=True
    return known


def repair_isolated(data,known,valid,owners,limit=16,frames=None,max_distance=None,eligible=None):
    missing=np.argwhere(valid&~known)
    if len(missing)>limit:return len(missing)
    for y,x in missing:
        if eligible is not None and not eligible[y,x]:continue
        candidates=np.argwhere(known&(owners==owners[y,x]))
        if not len(candidates):continue
        distance=((candidates-(y,x))**2).sum(-1);yy,xx=candidates[distance.argmin()]
        if max_distance is not None and distance.min()>max_distance**2:continue
        copy_sample(data,(y,x),(yy,xx),frames)
        # An isolated subpixel island has no compatible neighboring tangent
        # basis. Use its geometric normal rather than another chart's normal.
        if frames is None:data['normal_native'][y,x]=(.5,.5,1)
        known[y,x]=True
    return int((valid&~known).sum())
