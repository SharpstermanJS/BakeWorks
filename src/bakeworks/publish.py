"""Publish a completed local bake without deleting synced destination folders."""
import hashlib
import json
import os
import time
import uuid
from pathlib import Path


class PublishError(RuntimeError):
    pass


def retry_io(operation, checkpoint=lambda: None):
    for attempt in range(12):
        checkpoint()
        try:return operation()
        except PermissionError:
            if attempt==11:raise
            time.sleep(min(.05*2**attempt,.5))


def preflight(root, checkpoint=lambda: None):
    """Test writing/reading a new file, without requiring directory deletion."""
    root=Path(root);root.mkdir(parents=True,exist_ok=True)
    probe=root/('.bakeworks_write_'+uuid.uuid4().hex+'.tmp')
    payload=b'BakeWorks destination write check\n'
    try:
        with retry_io(lambda:probe.open('xb'),checkpoint) as stream:stream.write(payload)
        if retry_io(probe.read_bytes,checkpoint)!=payload:raise OSError('Destination read-back failed')
    except OSError as exc:
        raise PublishError(f'Cannot write baked files to {root}: {exc}. Choose a writable output folder.') from exc
    finally:
        try:
            if probe.exists():retry_io(probe.unlink)
        except OSError:pass  # A leftover probe must not invalidate a writable destination.


def reserve(root, name, checkpoint=lambda: None):
    root=Path(root).resolve();number=0
    while True:
        checkpoint()
        folder=root/(name if number==0 else f'{name}_{number:03d}')
        try:retry_io(folder.mkdir,checkpoint);return folder
        except FileExistsError:number+=1


def copy_verified(source, destination, checkpoint=lambda: None, progress=lambda amount:None):
    """Copy to a newly owned output file and verify bytes after closing handles."""
    source,destination=Path(source),Path(destination)
    def transfer():
        digest=hashlib.sha256()
        with source.open('rb') as incoming,destination.open('wb') as outgoing:
            while True:
                checkpoint();block=incoming.read(1024*1024)
                if not block:break
                outgoing.write(block);digest.update(block);progress(len(block))
            outgoing.flush();os.fsync(outgoing.fileno())
        return digest.hexdigest()
    expected=retry_io(transfer,checkpoint)
    def read_back():
        digest=hashlib.sha256()
        with destination.open('rb') as stream:
            while True:
                checkpoint();block=stream.read(1024*1024)
                if not block:break
                digest.update(block)
        return digest.hexdigest()
    actual=retry_io(read_back,checkpoint)
    if actual!=expected:raise PublishError(f'Output verification failed for {destination}')
    return {'bytes':destination.stat().st_size,'sha256':actual}


def publish(result, root, name, progress=lambda *args:None, checkpoint=lambda:None):
    """Commit the report last. On failure preserve the complete local recovery."""
    root=Path(root).resolve();recovery=Path(result['asset']).parent
    final=None
    try:
        final=reserve(root,name,checkpoint)
        files={key:Path(path) for key,path in result['textures'].items()}
        copies=[(path,final/path.name) for path in files.values()]
        copies.append((Path(result['asset']),final/'asset.blend'))
        total=sum(source.stat().st_size for source,dest in copies);done=0
        integrity={}
        for index,(source,dest) in enumerate(copies):
            # No existing user file is ever overwritten: final was reserved here.
            if dest.exists():raise PublishError(f'Unexpected existing output file: {dest}')
            def tick(amount):
                nonlocal done
                done+=amount
                progress(f'Publishing {dest.name} ({index+1}/{len(copies)})',.90+.085*min(done/max(total,1),1))
            integrity[dest.name]=copy_verified(source,dest,checkpoint,tick)
        published={**result,'asset':str(final/'asset.blend'),'output':str(final),
                   'textures':{key:str(final/path.name) for key,path in files.items()},
                   'publication':{'verified':True,'files':integrity,'packed_images':bool(result.get('packed_images'))}}
        # The disk report has no transient cache references. The private worker
        # response separately identifies a local library for dependable import.
        checkpoint()
        text=json.dumps(published,indent=2)
        def write_report():
            with (final/'bake_report.json').open('w',encoding='utf-8') as stream:
                stream.write(text);stream.flush();os.fsync(stream.fileno())
        retry_io(write_report,checkpoint)
        if json.loads(retry_io((final/'bake_report.json').read_text,checkpoint))['asset']!=published['asset']:
            raise PublishError('Published report verification failed')
        return {**published,'import_asset':result['asset']}
    except OSError as exc:
        raise PublishError(f'Publishing failed at {final or root}: {exc}. Complete local bake preserved at {recovery}.') from exc
    except PublishError as exc:
        raise PublishError(f'{exc}. Complete local bake preserved at {recovery}.') from exc
