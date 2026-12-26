"""Feature-aware shader inspection and lossless normal-pass routing."""
from contextlib import contextmanager
import colorsys
import numpy as np

_images={}

def reset():
    _images.clear()

def scalar(value):
    if value is None:return None
    if isinstance(value,(tuple,list)):
        if len(value)<3 or max(value[:3])-min(value[:3])>1e-8:return None
        return float(value[0])
    return float(value)

def _value(socket):
    value=getattr(socket,'default_value',None)
    try:return tuple(value)
    except TypeError:return value

def constant(socket,seen=None):
    if not socket.is_linked:return _value(socket)
    seen=set() if seen is None else seen
    link=socket.links[0];node=link.from_node;out=link.from_socket
    key=(node.as_pointer(),out.identifier)
    if key in seen:return None
    seen=seen|{key}
    get=lambda s:constant(s,seen)
    if node.mute:return None
    if node.type in ('VALUE','RGB'):return _value(out)
    if node.type=='REROUTE':return get(node.inputs[0])
    if node.type=='MIX_RGB':
        factor=scalar(get(node.inputs[0]));a=get(node.inputs[1]);b=get(node.inputs[2])
        if factor is not None and factor<=0:return a
        if node.blend_type=='MIX':
            if factor is not None and factor>=1:return b
            if a==b:return a
        if factor is None or a is None or b is None:return None
        if not isinstance(a,tuple) or not isinstance(b,tuple):return None
        aa=np.array(a[:3],np.float64);bb=np.array(b[:3],np.float64);mode=node.blend_type
        if mode=='MIX':blend=bb
        elif mode=='MULTIPLY':blend=aa*bb
        elif mode=='ADD':blend=aa+bb
        elif mode=='SUBTRACT':blend=aa-bb
        elif mode=='VALUE':
            h,s,v=colorsys.rgb_to_hsv(*aa);blend=np.array(colorsys.hsv_to_rgb(h,s,max(bb)))
        else:return None
        result=aa+min(max(factor,0),1)*(blend-aa)
        if node.use_clamp:result=np.clip(result,0,1)
        return tuple(result)+(1.,)
    if node.type=='INVERT':
        factor=scalar(get(node.inputs[0]));color=get(node.inputs[1])
        if factor is not None and isinstance(color,tuple):return tuple((1-factor)*v+factor*(1-v) for v in color[:3])+(1.,)
    if node.type=='MATH':
        a=scalar(get(node.inputs[0]));b=scalar(get(node.inputs[1]))
        if a is None:return None
        op=node.operation
        if op=='MULTIPLY' and b is not None:v=a*b
        elif op=='ADD' and b is not None:v=a+b
        elif op=='SUBTRACT' and b is not None:v=a-b
        elif op=='DIVIDE' and b not in (None,0):v=a/b
        elif op=='MINIMUM' and b is not None:v=min(a,b)
        elif op=='MAXIMUM' and b is not None:v=max(a,b)
        elif op=='ABSOLUTE':v=abs(a)
        else:return None
        return min(max(v,0),1) if node.use_clamp else v
    if node.type=='TEX_IMAGE' and node.image and node.extension in {'REPEAT','EXTEND'}:
        image=node.image
        if image.source not in {'FILE','GENERATED'}:return None
        space=image.colorspace_settings.name
        if space not in {'sRGB','Non-Color','Linear Rec.709','Linear'}:return None
        key=(image.as_pointer(),space,getattr(node.image_user,'frame_current',0))
        if key not in _images:
            data=np.empty(len(image.pixels),np.float32);image.pixels.foreach_get(data)
            if not len(data) or image.channels!=4:_images[key]=(None,None)
            else:
                data=data.reshape(-1,4);first=data[0].copy()
                alpha=float(first[3]) if np.all(data[:,3]==first[3]) else None
                color=None
                if alpha==1 and np.all(data[:,:3]==first[:3]):
                    rgb=first[:3].astype(np.float64)
                    # Float image buffers are scene-linear. Byte buffers
                    # expose encoded sRGB samples and need the transfer curve.
                    if space=='sRGB' and not image.is_float:
                        rgb=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
                    color=tuple(rgb)+(1.,)
                _images[key]=(color,alpha)
        color,alpha=_images[key]
        return alpha if out.name=='Alpha' else color
    return None

def plan(mats):
    from . import materials
    shaders=[materials.validate(mat) for mat in mats]
    active_coat=[p for p in shaders if not materials.zero(constant(p.inputs['Coat Weight']))]
    transmission=any(not materials.zero(constant(p.inputs['Transmission Weight'])) for p in shaders)
    channels=['base_color','roughness','metallic','emission','alpha','specular','diffuse_roughness']
    if transmission:channels.append('transmission')
    if any(scalar(constant(p.inputs['IOR']))!=1.5 for p in shaders):channels.append('ior')
    if any(constant(p.inputs['Specular Tint']) not in ((1.,1.,1.,1.),(1.,1.,1.)) for p in shaders):channels.append('specular_tint')
    normal_mode='NONE'
    if active_coat:
        channels+=['coat_weight','coat_roughness']
        if any(scalar(constant(p.inputs['Coat IOR']))!=1.5 for p in active_coat):channels.append('coat_ior')
        if any(constant(p.inputs['Coat Tint']) not in ((1.,1.,1.,1.),(1.,1.,1.)) for p in active_coat):channels.append('coat_tint')
        def normal_source(socket):
            while socket.is_linked and socket.links[0].from_node.type=='REROUTE':socket=socket.links[0].from_node.inputs[0]
            return socket.links[0].from_socket.as_pointer() if socket.is_linked else tuple(socket.default_value)
        normal_mode='BASE' if all(normal_source(p.inputs['Normal'])==normal_source(p.inputs['Coat Normal']) for p in active_coat) else 'SEPARATE'
    thin_values=[constant(p.inputs['Thin Wall']) for p in shaders if not materials.zero(constant(p.inputs['Transmission Weight'])) and 'Thin Wall' in p.inputs]
    if any(value is None for value in thin_values):raise RuntimeError('Spatially varying Thin Wall is unsupported; no transmission data was discarded.')
    thin={bool(value) for value in thin_values}
    if len(thin)>1:raise RuntimeError('Mixed thin-wall and solid transmission requires separate source bakes in this version; no material data was discarded.')
    return {'coat':bool(active_coat),'transmission':transmission,'coat_normal':normal_mode,'thin_wall':next(iter(thin),False),'channels':channels}

@contextmanager
def normal_pass(mats,coat=False):
    """Bake a chosen layer through native Cycles without mixing closure normals."""
    from . import materials
    saved=[]
    try:
        for mat in mats:
            p=next(n for n in mat.node_tree.nodes if n.type=='BSDF_PRINCIPLED');tree=mat.node_tree
            if not coat and materials.zero(constant(p.inputs['Coat Weight'])):continue
            normal=p.inputs['Normal'];weight=p.inputs['Coat Weight']
            saved.append((tree,normal,normal.links[0].from_socket if normal.is_linked else None,tuple(normal.default_value),
                          weight,weight.links[0].from_socket if weight.is_linked else None,weight.default_value))
            if coat:
                source=p.inputs['Coat Normal'].links[0].from_socket if p.inputs['Coat Normal'].is_linked else None
                for link in list(normal.links):tree.links.remove(link)
                if source:tree.links.new(source,normal)
                else:normal.default_value=p.inputs['Coat Normal'].default_value
            for link in list(weight.links):tree.links.remove(link)
            weight.default_value=0
        yield
    finally:
        for tree,normal,source,value,weight,wsource,wvalue in saved:
            for link in list(normal.links):tree.links.remove(link)
            normal.default_value=value
            if source:tree.links.new(source,normal)
            for link in list(weight.links):tree.links.remove(link)
            weight.default_value=wvalue
            if wsource:tree.links.new(wsource,weight)
