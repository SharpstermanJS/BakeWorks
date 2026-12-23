"""Copy and evaluate source shader data without vendor-specific code."""
import bpy

CHANNELS = {
    'base_color':('Base Color','COLOR'), 'roughness':('Roughness','VALUE'),
    'metallic':('Metallic','VALUE'), 'emission':('Emission Color','COLOR'),
    'alpha':('Alpha','VALUE'), 'specular':('Specular IOR Level','VALUE'),
    'diffuse_roughness':('Diffuse Roughness','VALUE'),
    'transmission':('Transmission Weight','VALUE'),
    'ior':('IOR','VALUE'),
}


def principled(material):
    if not material or not material.use_nodes:
        raise RuntimeError(f'Material {material.name if material else "<empty slot>"}: enable nodes and use a Principled BSDF.')
    tree=material.node_tree
    output=next((n for n in tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    if not output or not output.inputs['Surface'].is_linked:
        raise RuntimeError(f'Material {material.name}: no connected surface output.')
    node=output.inputs['Surface'].links[0].from_node
    while node.type=='REROUTE':
        if not node.inputs[0].is_linked:raise RuntimeError(f'Material {material.name}: Surface reroute is disconnected.')
        node=node.inputs[0].links[0].from_node
    if node.type!='BSDF_PRINCIPLED':
        raise RuntimeError(f'Material {material.name}: {node.bl_label} at Surface is unsupported. Use one Principled BSDF; shader mixtures cannot be silently flattened.')
    if output.inputs['Volume'].is_linked:
        raise RuntimeError(f'Material {material.name}: volume shaders cannot be baked into a surface atlas.')
    if output.inputs['Displacement'].is_linked:
        raise RuntimeError(f'Material {material.name}: material-output displacement is unsupported. Freeze geometric displacement with a modifier and use an explicit normal/bump chain.')
    return node,output


def constant(socket, seen=None):
    if not socket.is_linked:
        value=getattr(socket,'default_value',None)
        try: return tuple(value)
        except TypeError: return value
    n=socket.links[0].from_node
    if n.type=='VALUE': return n.outputs[0].default_value
    if n.type=='RGB': return tuple(n.outputs[0].default_value)
    if n.type=='MIX_RGB':
        a,b=constant(n.inputs[1]),constant(n.inputs[2])
        if a==b and n.blend_type=='MIX': return a
    return None


def zero(value):
    if value is None: return False
    if isinstance(value,tuple): return all(abs(v)<1e-8 for v in value[:3])
    return abs(value)<1e-8


def validate(material):
    p,out=principled(material)
    for name in ('Subsurface Weight','Anisotropic','Sheen Weight','Thin Film Thickness'):
        if name in p.inputs and not zero(constant(p.inputs[name])):
            raise RuntimeError(f'Material {material.name}: active {name} is not represented by this PBR atlas. Set it to zero or use a supported material.')
    if not zero(constant(p.inputs['Coat Weight'])):
        raise RuntimeError(f'Material {material.name}: active coat is not supported yet; independent coat normals cannot fit one normal map.')
    if 'Thin Wall' in p.inputs and not zero(constant(p.inputs['Thin Wall'])):
        raise RuntimeError(f'Material {material.name}: Thin Wall transmission is unsupported in this unified material.')
    tint=constant(p.inputs['Specular Tint'])
    if tint is None or not isinstance(tint,tuple) or any(abs(v-1)>1e-6 for v in tint[:3]):
        raise RuntimeError(f'Material {material.name}: colored/texture-driven Specular Tint is not supported yet.')
    return p


def copy_material(material, source, cache):
    validate(material)
    def coordinates(node):
        generated=node.type=='TEX_COORD' and node.outputs['Generated'].is_linked
        generated|=node.type.startswith('TEX_') and node.type not in {'TEX_COORD','TEX_IMAGE','TEX_ENVIRONMENT'} and 'Vector' in node.inputs and not node.inputs['Vector'].is_linked
        if generated and any(m.show_viewport for m in source.modifiers):
            raise RuntimeError(f'{source.name}: Generated coordinates with modifiers require a stable explicit Object/UV/named-attribute coordinate input in this version.')
        if node.type=='TEX_COORD' and getattr(node,'from_instancer',False):
            raise RuntimeError(f'{source.name}: From Instancer coordinates must be frozen into a named attribute before baking.')
    # Recursively copy groups so coordinate fixes never mutate shared originals.
    def clone(tree):
        ptr=tree.as_pointer()
        if ptr in cache: return cache[ptr]
        new=tree.copy();cache[ptr]=new
        for n in new.nodes:
            coordinates(n)
            if n.type=='OBJECT_INFO' and n.outputs['Random'].is_linked:
                raise RuntimeError(f'{source.name}: Object Info Random requires an explicit stable attribute before baking.')
            if n.type=='GROUP' and n.node_tree: n.node_tree=clone(n.node_tree)
            if n.type=='ATTRIBUTE' and n.attribute_type=='OBJECT' and n.attribute_name=='scale':
                value=new.nodes.new('ShaderNodeCombineXYZ')
                for i,v in enumerate(source.scale): value.inputs[i].default_value=v
                for link in list(n.outputs['Vector'].links): new.links.new(value.outputs[0],link.to_socket)
        return new
    result=material.copy();result.name='BW_temp_'+material.name
    # Material.copy already gives a distinct top-level tree; recurse its groups.
    for node in result.node_tree.nodes:
        coordinates(node)
        if node.type=='OBJECT_INFO' and node.outputs['Random'].is_linked:
            raise RuntimeError(f'{source.name}: Object Info Random requires an explicit stable attribute before baking.')
        if node.type=='GROUP' and node.node_tree: node.node_tree=clone(node.node_tree)
        if node.type=='ATTRIBUTE' and node.attribute_type=='OBJECT' and node.attribute_name=='scale':
            val=result.node_tree.nodes.new('ShaderNodeCombineXYZ')
            for i,v in enumerate(source.scale): val.inputs[i].default_value=v
            for link in list(node.outputs['Vector'].links):result.node_tree.links.new(val.outputs[0],link.to_socket)
    return result


def route(material, channel, weighted=False):
    # Principled node remains available after output rewiring.
    tree=material.node_tree;n=tree.nodes;l=tree.links
    p=next(x for x in n if x.type=='BSDF_PRINCIPLED')
    output=next(x for x in n if x.type=='OUTPUT_MATERIAL' and x.is_active_output)
    if channel=='normal_native':
        l.new(p.outputs['BSDF'],output.inputs['Surface']);return
    for node in list(n):
        if node.get('bw_route'): n.remove(node)
    def new(kind):
        x=n.new(kind);x['bw_route']=True;return x
    def feed(sock,dest):
        if sock.is_linked:l.new(sock.links[0].from_socket,dest)
        else:
            v=sock.default_value
            try:dest.default_value=v
            except (ValueError,TypeError):dest.default_value=tuple(v)[:3]
    alpha=new('ShaderNodeMath');alpha.operation='MULTIPLY';alpha.use_clamp=True
    feed(p.inputs['Alpha'],alpha.inputs[0]);alpha.inputs[1].default_value=1
    emit=new('ShaderNodeEmission')
    if channel=='coverage':emit.inputs['Color'].default_value=(1,1,1,1)
    elif channel=='source_id':emit.inputs['Color'].default_value=(float(material.get('bw_owner',1)),)*3+(1,)
    elif channel=='alpha':l.new(alpha.outputs[0],emit.inputs['Color'])
    elif channel=='normal_world':
        norm=new('ShaderNodeVectorMath');norm.operation='NORMALIZE'
        if p.inputs['Normal'].is_linked:feed(p.inputs['Normal'],norm.inputs[0])
        else:
            geom=new('ShaderNodeNewGeometry');l.new(geom.outputs['Normal'],norm.inputs[0])
        enc=new('ShaderNodeVectorMath');enc.operation='MULTIPLY_ADD';enc.inputs[1].default_value=(.5,)*3;enc.inputs[2].default_value=(.5,)*3
        l.new(norm.outputs[0],enc.inputs[0]);l.new(enc.outputs[0],emit.inputs['Color'])
    else:
        socket_name,kind=CHANNELS[channel]
        if socket_name not in p.inputs:
            emit.inputs['Color'].default_value=(0,0,0,1)
        elif kind=='VALUE':
            math=new('ShaderNodeMath');math.operation='MULTIPLY';math.inputs[1].default_value=1
            feed(p.inputs[socket_name],math.inputs[0]);l.new(math.outputs[0],emit.inputs['Color'])
        else:feed(p.inputs[socket_name],emit.inputs['Color'])
        if channel=='emission':
            scale=new('ShaderNodeVectorMath');scale.operation='SCALE'
            if emit.inputs['Color'].is_linked:l.new(emit.inputs['Color'].links[0].from_socket,scale.inputs[0])
            else:scale.inputs[0].default_value=emit.inputs['Color'].default_value[:3]
            feed(p.inputs['Emission Strength'],scale.inputs['Scale']);l.new(scale.outputs[0],emit.inputs['Color'])
    if weighted and channel!='alpha':
        scale=new('ShaderNodeVectorMath');scale.operation='SCALE'
        if emit.inputs['Color'].is_linked:l.new(emit.inputs['Color'].links[0].from_socket,scale.inputs[0])
        else:scale.inputs[0].default_value=emit.inputs['Color'].default_value[:3]
        l.new(alpha.outputs[0],scale.inputs['Scale']);l.new(scale.outputs[0],emit.inputs['Color'])
    l.new(emit.outputs[0],output.inputs['Surface'])


def final_material(name,paths,settings,constants):
    m=bpy.data.materials.new(name);m.use_nodes=True
    n=m.node_tree.nodes;l=m.node_tree.links;p=n.get('Principled BSDF')
    p.location=(500,100);n['Material Output'].location=(820,100)
    images={}
    for index,(channel,path) in enumerate(paths.items()):
        im=bpy.data.images.load(str(path),check_existing=False)
        im.colorspace_settings.name='sRGB' if channel=='base_color' else 'Non-Color'
        tex=n.new('ShaderNodeTexImage');tex.image=im;tex.label=channel.replace('_',' ').title();tex.location=(-800,-index*270)
        images[channel]=tex
    for channel,(socket,_) in CHANNELS.items():
        if socket not in p.inputs:continue
        if channel in images and channel not in ('base_color','emission'):
            l.new(images[channel].outputs['Color'],p.inputs[socket])
        elif channel in constants:p.inputs[socket].default_value=constants[channel]
    ao=n.new('ShaderNodeMixRGB');ao.blend_type='MULTIPLY';ao.label='Geometric AO (albedo texture remains unlit)'
    ao.inputs[0].default_value=settings.get('ao_strength',1.0);ao.location=(0,200)
    l.new(images['base_color'].outputs['Color'],ao.inputs[1]);l.new(images['ao'].outputs['Color'],ao.inputs[2]);l.new(ao.outputs[0],p.inputs['Base Color'])
    l.new(images['emission'].outputs['Color'],p.inputs['Emission Color']);p.inputs['Emission Strength'].default_value=1
    normal=n.new('ShaderNodeNormalMap');normal.uv_map='BakeWorksUV';normal.inputs['Strength'].default_value=1;normal.location=(120,-150)
    color=images['normal'].outputs['Color']
    if settings.get('normal_y','OPENGL')=='DIRECTX':
        sep=n.new('ShaderNodeSeparateXYZ');comb=n.new('ShaderNodeCombineXYZ');invert=n.new('ShaderNodeMath');invert.operation='SUBTRACT';invert.inputs[0].default_value=1
        l.new(color,sep.inputs[0]);l.new(sep.outputs['Y'],invert.inputs[1]);l.new(sep.outputs['X'],comb.inputs['X']);l.new(invert.outputs[0],comb.inputs['Y']);l.new(sep.outputs['Z'],comb.inputs['Z']);color=comb.outputs[0]
    l.new(color,normal.inputs['Color']);l.new(normal.outputs[0],p.inputs['Normal'])
    m['bakeworks_material']=True
    return m
