"""BakeWorks 0.4.6: validated decal receivers and isolated atlas compositing."""
bl_info={'name':'BakeWorks','author':'BakeWorks contributors','version':(0,4,6),'blender':(5,0,0),
         'location':'3D View > Sidebar > BakeWorks','category':'Material'}

import bpy
import textwrap
from pathlib import Path
from bpy.props import BoolProperty,EnumProperty,FloatProperty,IntProperty,PointerProperty,StringProperty
from .jobs import BakeJob
from .atlas import automatic_padding
from bpy_extras.io_utils import ExportHelper
from . import export_glb
from .errors import BakeFailure,describe

_active_job=None

def _clear_error(state):
    state.error_details='';state.error_log='';state.show_error_details=False


def _store_error(state,error,log_path=''):
    summary,details=describe(error)
    state.stage=summary;state.error_details=details;state.error_log=str(log_path) if log_path else ''
    state.show_error_details=False;state.progress=0
    return summary


def _wrapped_labels(layout,text,context):
    region=getattr(context,'region',None)
    scale=getattr(context.preferences.system,'ui_scale',1.) or 1.
    columns=max(18,int((getattr(region,'width',300) or 300)/(7*scale))-4)
    for paragraph in text.splitlines():
        for line in textwrap.wrap(paragraph,width=columns,break_on_hyphens=False) or ['']:
            layout.label(text=line)


def _open_log(path):
    return bpy.ops.wm.path_open(filepath=str(path))


def _enable_padding_override(settings,context):
    if settings.override_padding:settings.margin=automatic_padding(int(settings.resolution))


class BW_Settings(bpy.types.PropertyGroup):
    resolution:EnumProperty(name='Resolution',items=[(str(r),str(r),'') for r in (64,128,256,512,1024,2048,4096,8192)],default='2048')
    override_padding:BoolProperty(name='Override padding',default=False,update=_enable_padding_override,description='Use an exact pixel value instead of automatic padding; unusable layouts stop with an error')
    margin:IntProperty(name='Padding (px)',default=8,min=0,max=64,description='Exact manual padding per island; not reduced automatically')
    auto_padding:IntProperty(name='Up to (px)',get=lambda s:automatic_padding(int(s.resolution)),description='Automatic upper limit; crowded layouts may use less. The completed bake reports the actual value')
    output_dir:StringProperty(name='Output folder',subtype='DIR_PATH',default='//BakeWorks/')
    normal_y:EnumProperty(name='Normal orientation',items=[('OPENGL','OpenGL (+Y)',''),('DIRECTX','DirectX (-Y)','')],default='OPENGL')
    samples:IntProperty(name='Samples',default=32,min=1,max=512)
    ao_strength:FloatProperty(name='Apply AO',default=1,min=0,max=1)
    decal_distance:FloatProperty(name='Decal distance',default=0,min=0,description='Zero chooses a distance from asset size',subtype='DISTANCE')
    hide_originals:BoolProperty(name='Hide originals after success',default=True)
    advanced:BoolProperty(name='Advanced',default=False)
    target_auto_uv:BoolProperty(name='Generate target UVs',default=False)
    triangulate_output:BoolProperty(name='Triangulate Output',default=True,description='Triangulate only the evaluated output copy; bake and export the same triangles. Apply identical splits to a matching cage')
    cage_extrusion:FloatProperty(name='Cage extrusion',default=0,min=0,description='Zero chooses an automatic distance',subtype='DISTANCE')
    max_ray_distance:FloatProperty(name='Maximum ray distance',default=0,min=0,description='Zero chooses an automatic distance',subtype='DISTANCE')
    custom_cage:PointerProperty(name='Custom cage',type=bpy.types.Object)
    export_material_handling:EnumProperty(name='Material Handling',items=[
        ('SINGLE','Single Material','One material and Texture Set; export transmission as opaque while retaining coverage opacity and supported PBR properties'),
        ('PRESERVE_TRANSMISSION','Preserve Transmission','Keep transmission and split material slots only for render class or IOR, sharing the existing atlas')],
        default='SINGLE',description='GLB export only; the baked Blender asset and textures remain unchanged')


class BW_State(bpy.types.PropertyGroup):
    running:BoolProperty(default=False,options={'SKIP_SAVE'})
    cancel:BoolProperty(default=False,options={'SKIP_SAVE'})
    stage:StringProperty(default='Select the asset in Object Mode',options={'SKIP_SAVE'})
    progress:FloatProperty(default=0,min=0,max=1,options={'SKIP_SAVE'})
    error_details:StringProperty(default='',options={'SKIP_SAVE'})
    error_log:StringProperty(default='',subtype='FILE_PATH',options={'SKIP_SAVE'})
    show_error_details:BoolProperty(name='Error Details',default=False,options={'SKIP_SAVE'})


class _BakeOperator:
    """Shared behavior only: never register this mixin as an RNA operator."""
    _timer=None

    @classmethod
    def poll(cls,context):
        if context.mode!='OBJECT':
            cls.poll_message_set('Switch to Object Mode to bake the selected asset.');return False
        if context.window_manager.bakeworks_state.running:
            cls.poll_message_set('Wait for the active bake to finish, or cancel it.');return False
        if not context.selected_objects:
            cls.poll_message_set('Select the asset geometry to bake.');return False
        return True

    def execute(self,context):
        global _active_job
        state=context.window_manager.bakeworks_state;_clear_error(state)
        settings=context.scene.bakeworks
        names=[o.name for o in context.selected_objects]
        to_target=self.bl_idname.endswith('bake_to_target')
        active=context.active_object
        if to_target and (active is None or active.type!='MESH' or len(names)<2):
            self.report({'ERROR'},_store_error(state,RuntimeError('Select sources, then select a separate mesh target last.')));return {'CANCELLED'}
        if to_target:
            names.remove(active.name)
            if settings.custom_cage and settings.custom_cage.name in names:names.remove(settings.custom_cage.name)
        if any(o.type not in {'MESH','CURVE','SURFACE','FONT','META'} for o in context.selected_objects):
            self.report({'ERROR'},_store_error(state,RuntimeError('Select geometry objects only; deselect lights, cameras and empties.')));return {'CANCELLED'}
        config={k:getattr(settings,k) for k in ('margin','override_padding','normal_y','samples','ao_strength','decal_distance')}
        config['resolution']=int(settings.resolution)
        if to_target:
            config.update(mode='TARGET',target_name=active.name,target_auto_uv=settings.target_auto_uv,triangulate_output=settings.triangulate_output,
                          cage_extrusion=settings.cage_extrusion,max_ray_distance=settings.max_ray_distance,
                          cage_name=settings.custom_cage.name if settings.custom_cage else '')
        active=context.active_object if context.active_object in context.selected_objects else context.selected_objects[0]
        config['asset_name']=active.name+'_Baked'
        root=bpy.path.abspath(settings.output_dir)
        if not bpy.data.filepath and settings.output_dir.startswith('//'):
            root=str(Path.home()/'Documents'/'BakeWorks')
        source_objects=[obj for obj in context.selected_objects if not to_target or (obj!=active and obj!=settings.custom_cage)]
        try:_active_job=BakeJob(context.scene,names,config,root,source_objects=source_objects,target_object=active if to_target else None,cage_object=settings.custom_cage if to_target else None)
        except Exception as exc:self.report({'ERROR'},_store_error(state,exc));return {'CANCELLED'}
        state=context.window_manager.bakeworks_state;state.running=True;state.cancel=False;state.progress=0;state.stage='Preparing scene snapshot'
        self._started=False;self._hide=settings.hide_originals
        self._timer=context.window_manager.event_timer_add(.2,window=context.window)
        context.window_manager.modal_handler_add(self)
        return {'RUNNING_MODAL'}

    def finish(self,context):
        global _active_job
        if self._timer:context.window_manager.event_timer_remove(self._timer);self._timer=None
        context.window_manager.bakeworks_state.running=False
        _active_job=None

    def modal(self,context,event):
        global _active_job
        state=context.window_manager.bakeworks_state
        if event.type=='ESC' or state.cancel:
            job=_active_job
            try:
                job.cancel();state.stage='Cancelled — originals preserved';state.progress=0
                if job.recovery_path:state.stage+='; completed bake kept at '+str(job.recovery_path)
                if job.cleanup_warnings:self.report({'WARNING'},job.cleanup_warnings[0])
            except Exception as exc:
                state.stage='Cancellation could not finish: '+str(exc);self.report({'ERROR'},state.stage)
            finally:self.finish(context)
            return {'CANCELLED'}
        if event.type!='TIMER':return {'PASS_THROUGH'}
        try:
            if not self._started:_active_job.start();self._started=True
            status=_active_job.poll();state.stage=status['stage'];state.progress=status['progress']
            for area in context.screen.areas:area.tag_redraw()
            if status.get('state')=='DONE':
                obj,result=_active_job.import_result(context,self._hide)
                _clear_error(state)
                state.stage=f"Complete: {obj.name}; padding {result['margin']} px";state.progress=1
                self.report({'INFO'},'Bake saved to '+str(_active_job.output))
                for message in result.get('decal_receiver_messages',[]):self.report({'INFO'},message)
                if result.get('uv_warnings'):self.report({'WARNING'},result['uv_warnings'][0])
                if result.get('cleanup_warnings'):self.report({'WARNING'},'Bake complete; temporary folder cleanup was blocked. Textures were preserved. '+str(_active_job.folder))
                self.finish(context);return {'FINISHED'}
            if status.get('state') in {'ERROR','CANCELLED'}:
                if status.get('error_details'):raise BakeFailure(status['stage'],status['error_details'])
                raise RuntimeError(status['stage'])
        except Exception as exc:
            summary,details=describe(exc);log_path=''
            try:
                if _active_job:
                    try:
                        log=_active_job.cancel(keep_log=True)
                        if log:log_path=str(log)
                        elif (_active_job.folder/'worker.log').is_file():log_path=str(_active_job.folder/'worker.log')
                        if _active_job.recovery_path and str(_active_job.recovery_path) not in details:
                            details+='\n\nCompleted local bake kept at '+str(_active_job.recovery_path)
                        if _active_job.cleanup_warnings:details+='\n\nCleanup incomplete; some temporary files may remain.'
                    except Exception as cleanup_error:details+='\n\nCleanup also failed: '+str(cleanup_error)
                _store_error(state,BakeFailure(summary,details),log_path);self.report({'ERROR'},summary)
            finally:self.finish(context)
            return {'CANCELLED'}
        return {'RUNNING_MODAL'}


class BW_OT_Bake(_BakeOperator,bpy.types.Operator):
    bl_idname='bakeworks.bake';bl_label='Bake'
    bl_description='Bake selected evaluated geometry and floating decals to one PBR atlas'


class BW_OT_BakeToTarget(_BakeOperator,bpy.types.Operator):
    bl_idname='bakeworks.bake_to_target';bl_label='Bake to Target'
    bl_description='Project selected sources onto a copy of the active mesh using its UV atlas'
    @classmethod
    def poll(cls,context):
        if not super().poll(context):return False
        if len(context.selected_objects)<=1 or context.active_object not in context.selected_objects or context.active_object.type!='MESH':
            cls.poll_message_set('Select sources, then select a separate mesh target last.');return False
        return True


class BW_OT_ExportGLB(bpy.types.Operator,ExportHelper):
    bl_idname='bakeworks.export_glb';bl_label='Export GLB'
    bl_description='Export the active baked asset with embedded PBR textures; originals are preserved'
    filename_ext='.glb'
    filter_glob:StringProperty(default='*.glb',options={'HIDDEN'})

    @classmethod
    def poll(cls,context):
        return not context.window_manager.bakeworks_state.running and export_glb.selected_output(context) is not None

    def invoke(self,context,event):
        if not self.filepath:self.filepath=bpy.path.clean_name(context.active_object.name)+'.glb'
        return ExportHelper.invoke(self,context,event)

    def execute(self,context):
        try:
            obj=export_glb.selected_output(context)
            if obj is None:raise RuntimeError('Select an existing BakeWorks output mesh in Object Mode.')
            path=export_glb.export(context,obj,self.filepath,material_handling=context.scene.bakeworks.export_material_handling)
        except export_glb.ExportCancelled as exc:
            self.report({'INFO'},str(exc));return {'CANCELLED'}
        except Exception as exc:
            self.report({'ERROR'},'GLB export failed: '+str(exc));return {'CANCELLED'}
        self.report({'INFO'},'GLB saved to '+str(path))
        notes=export_glb.last_export_report.get('approximations',[])+export_glb.last_export_report.get('importer_notes',[])
        if notes:self.report({'WARNING'},'GLB saved with material compatibility notes; see '+str(path.with_suffix('.bakeworks.json')))
        return {'FINISHED'}


class BW_OT_Cancel(bpy.types.Operator):
    bl_idname='bakeworks.cancel';bl_label='Cancel'
    def execute(self,context):context.window_manager.bakeworks_state.cancel=True;return {'FINISHED'}


class BW_OT_OpenErrorLog(bpy.types.Operator):
    bl_idname='bakeworks.open_error_log';bl_label='Open Full Log'
    bl_description='Open the complete saved error log in its default application'
    def execute(self,context):
        value=context.window_manager.bakeworks_state.error_log
        path=Path(value) if value else None
        if path is None or not path.is_file():
            self.report({'WARNING'},'The error log is no longer available.');return {'CANCELLED'}
        try:
            if 'FINISHED' not in _open_log(path):raise RuntimeError('No application opened the file')
        except Exception:
            self.report({'WARNING'},'Could not open the log with its default application: '+str(path));return {'CANCELLED'}
        return {'FINISHED'}


class BW_PT_Panel(bpy.types.Panel):
    bl_label='BakeWorks';bl_idname='BW_PT_panel';bl_space_type='VIEW_3D';bl_region_type='UI';bl_category='BakeWorks'
    def draw(self,context):
        layout=self.layout;s=context.scene.bakeworks;state=context.window_manager.bakeworks_state
        col=layout.column();col.enabled=not state.running
        col.prop(s,'resolution');col.prop(s,'output_dir');col.operator('bakeworks.bake',icon='RENDER_STILL')
        col.operator('bakeworks.bake_to_target',icon='MOD_SHRINKWRAP')
        col.operator('bakeworks.export_glb',icon='EXPORT')
        if state.running:
            if hasattr(layout,'progress'):layout.progress(factor=state.progress,type='BAR',text=f'{state.progress:.0%}')
            else:layout.label(text=f'{state.progress:.0%}')
            layout.operator('bakeworks.cancel',icon='CANCEL')
        _wrapped_labels(layout,state.stage,context)
        col=layout.column();col.enabled=not state.running
        col.prop(s,'advanced',icon='TRIA_DOWN' if s.advanced else 'TRIA_RIGHT',emboss=False)
        if s.advanced:
            box=col.box()
            row=box.row(align=True);row.prop(s,'override_padding')
            value=row.row(align=True);value.enabled=s.override_padding
            value.prop(s,'margin' if s.override_padding else 'auto_padding')
            for key in ('normal_y','samples','ao_strength','decal_distance','hide_originals'):box.prop(s,key)
            box.label(text='Decals: priority, then name; later wins')
            box=col.box();box.label(text='Bake to Target')
            for key in ('triangulate_output','target_auto_uv','cage_extrusion','max_ray_distance','custom_cage'):box.prop(s,key)
            box=col.box();box.label(text='Export Options')
            box.prop(s,'export_material_handling')
            if s.export_material_handling=='SINGLE':box.label(text='Transmission exports as opaque; alpha is retained')
        if state.error_details:
            layout.prop(state,'show_error_details',icon='TRIA_DOWN' if state.show_error_details else 'TRIA_RIGHT',emboss=False)
            if state.show_error_details:
                box=layout.box();_wrapped_labels(box,state.error_details,context)
                row=box.row();row.enabled=bool(state.error_log)
                row.operator('bakeworks.open_error_log',icon='TEXT')
                if not state.error_log:box.label(text='No full log is available for this error.')


_classes=(BW_Settings,BW_State,BW_OT_Bake,BW_OT_BakeToTarget,BW_OT_ExportGLB,BW_OT_Cancel,BW_OT_OpenErrorLog,BW_PT_Panel)
def register():
    for cls in _classes:bpy.utils.register_class(cls)
    bpy.types.Scene.bakeworks=PointerProperty(type=BW_Settings)
    bpy.types.WindowManager.bakeworks_state=PointerProperty(type=BW_State)

def unregister():
    global _active_job
    if _active_job:_active_job.cancel();_active_job=None
    if hasattr(bpy.types.WindowManager,'bakeworks_state'):del bpy.types.WindowManager.bakeworks_state
    if hasattr(bpy.types.Scene,'bakeworks'):del bpy.types.Scene.bakeworks
    for cls in reversed(_classes):bpy.utils.unregister_class(cls)
