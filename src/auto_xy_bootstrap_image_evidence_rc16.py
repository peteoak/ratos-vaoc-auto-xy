#!/usr/bin/env python3
"""Offline-only RC16 four-image nozzle bootstrap evidence analyzer.

NO Klipper commands, printer access, camera HTTP or offset writes.
Image observations remain UNTRUSTED until the separate four-pose temporal
proof succeeds. A positive result is advisory and NEVER print authorization.

An operator-supplied manifest is NOT cryptographic evidence that the printer
actually executed those poses; live supervised qualification must obtain
separately trusted command-completion and motor/homing receipts.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat

import cv2
import numpy as np

from auto_xy_detector_rc16_motion import (
    MIN_RADIUS, MAX_RADIUS, COARSE_SEARCH_RADIUS_PX,
    COARSE_MIN_SCORE, COARSE_LOCAL_MIN_RELATIVE_SCORE,
    COARSE_MAX_HOUGH_ERROR_PX, _coarse_nozzle_location,
    _local_annular_corrob,
)
from auto_xy_motion_reacquisition_rc16 import (
    LABELS, POSES, COMMISSIONED_BOOTSTRAP_LIMIT_PX,
    SWEEP_EXTRA_ENVELOPE_PX, ReacquisitionRefused,
    propose_motion_reacquisition,
)

MAX_IMAGE_BYTES = 12 * 1024 * 1024
MAX_PIXELS = 16 * 1024 * 1024
MAX_MANIFEST_BYTES = 16 * 1024
IMAGE_SUFFIXES = {'.jpg', '.jpeg', '.png'}
SESSION_RE = re.compile(r'^[A-Za-z0-9_-]{8,100}$')


class EvidenceRefused(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise EvidenceRefused(message)


def _xy(value, what):
    require(isinstance(value, (list,tuple)) and len(value)==2
            and all(type(v) in (int,float) and math.isfinite(v) for v in value),
            'Invalid '+what)
    return (float(value[0]),float(value[1]))


def _read_image(root, filename):
    """No symlinks, traversal, huge or special device. No writes to source."""
    require(isinstance(filename,str) and filename
            and len(filename)<160 and not Path(filename).is_absolute()
            and '/' not in filename and '\\' not in filename
            and filename not in ('.','..')
            and Path(filename).suffix.lower() in IMAGE_SUFFIXES,
            'Unsafe image filename')
    path=root/filename
    info=path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink==1
            and 0 < info.st_size <= MAX_IMAGE_BYTES,
            'Missing, linked or oversized image: '+filename)
    flags=os.O_RDONLY | getattr(os,'O_NOFOLLOW',0)
    fd=os.open(path,flags)
    with os.fdopen(fd,'rb') as source:
        before=os.fstat(source.fileno())
        require((before.st_dev,before.st_ino,before.st_size,before.st_mtime_ns)
                ==(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns),
                'Image changed before reading')
        data=source.read(MAX_IMAGE_BYTES+1)
        after=os.fstat(source.fileno())
        require(len(data)==info.st_size
                and (after.st_dev,after.st_ino,after.st_size,after.st_mtime_ns)
                ==(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns),
                'Image changed during reading')
    decoded=cv2.imdecode(np.frombuffer(data,dtype=np.uint8),cv2.IMREAD_COLOR)
    require(decoded is not None and decoded.ndim==3
            and 0 < decoded.shape[0]*decoded.shape[1]<=MAX_PIXELS,
            'Invalid or excessive camera frame')
    return decoded, hashlib.sha256(data).hexdigest()


def enumerate_untrusted_rims(frame, *, label, commissioned_center_px,
                             commissioned_radius_px):
    """Conservative Hough+independent annular candidates, NOT nozzle identity.

    A 355px bounded search is ONLY for advisory candidate enumeration at
    commanded extreme poses. This does NOT change production's 96px guard.
    """
    require(label in LABELS,'Unknown evidence pose')
    require(isinstance(frame,np.ndarray) and frame.dtype==np.uint8
            and frame.ndim==3 and frame.shape[2]==3
            and frame.shape[0]*frame.shape[1]<=MAX_PIXELS,
            'Invalid image array')
    centre=np.asarray(_xy(commissioned_center_px,'commissioned centre'),dtype=float)
    radius=float(commissioned_radius_px)
    require(math.isfinite(radius) and MIN_RADIUS <= radius <= MAX_RADIUS,
            'Commissioned radius unavailable')
    gray=cv2.cvtColor(frame,cv2.COLOR_BGR2GRAY)
    mean=float(gray.mean())
    require(mean>=45.0, 'Image too dark for reliable untrusted multi-circle search')
    # The globally strongest annular edge feature is only a reference score:
    # candidate must independently have a near-global-strength LOCAL annulus.
    coarse, global_score=_coarse_nozzle_location(
        gray, centre, radius,
        search_radius_px=COARSE_SEARCH_RADIUS_PX)
    smoothed=cv2.GaussianBlur(gray,(7,7),1.5)
    found=cv2.HoughCircles(smoothed,cv2.HOUGH_GRADIENT,
                           dp=1.25,minDist=105,param1=105,param2=36,
                           minRadius=MIN_RADIUS,maxRadius=MAX_RADIUS)
    if found is None:
        return [],{'roi_mean':round(mean,2),
                   'hough_raw_candidates':0,
                   'annular_global_score':round(global_score,4),
                   'reason':'No Hough circles'}
    all_circles=np.asarray(found[0],dtype=float)
    maxdist=(COMMISSIONED_BOOTSTRAP_LIMIT_PX
             if label.startswith('zero') else
             COMMISSIONED_BOOTSTRAP_LIMIT_PX+SWEEP_EXTRA_ENVELOPE_PX)
    within=[]
    for circle in all_circles:
        point=circle[:2]
        if (not np.all(np.isfinite(circle))
                or not MIN_RADIUS<=circle[2]<=MAX_RADIUS
                or abs(float(circle[2])-radius)>18.
                or np.linalg.norm(point-centre)>maxdist):
            continue
        within.append(circle)
    # Fail closed rather than silently truncating candidates to a count that
    # might make an ambiguous scene look unique.
    require(len(within)<=12,'Too many plausible rings in nozzle search envelope')
    qualified=[]
    for circle in within:
        if not _local_annular_corrob(gray,(0,0),circle,radius,global_score):
            continue
        qualified.append({
            'center_px':[round(float(circle[0]),3),round(float(circle[1]),3)],
            'radius_px':round(float(circle[2]),3),
            'hough_rim':True,
            'annular_corrob':True,
            'normal_light':True,
        })
    return qualified,{
        'roi_mean':round(mean,2),
        'hough_raw_candidates':len(all_circles),
        'bounded_candidates':len(within),
        'independently_annular_supported':len(qualified),
        'annular_global_score':round(global_score,4),
        'annular_global_center_px':[round(float(x),2) for x in coarse],
    }


def load_manifest(path):
    path=Path(path)
    require(path.is_file() and not path.is_symlink()
            and path.stat().st_size <= MAX_MANIFEST_BYTES,
            'Missing, linked or oversized replay manifest')
    try:
        manifest=json.loads(path.read_text(encoding='utf-8'))
    except (UnicodeError,ValueError) as exc:
        raise EvidenceRefused('Invalid replay manifest JSON') from exc
    require(isinstance(manifest,dict)
            and manifest.get('schema')==1
            and type(manifest.get('tool')) is int
            and manifest['tool'] in (0,1),
            'Invalid replay schema/tool')
    commissioned_center=_xy(manifest.get('commissioned_center_px'),
                            'commissioned centre')
    radius=manifest.get('commissioned_radius_px')
    require(type(radius) in (float,int) and math.isfinite(radius)
            and 115<=radius<=185,'Invalid commissioned rim radius')
    session=manifest.get('session_id')
    epoch=manifest.get('homing_epoch')
    require(isinstance(session,str) and SESSION_RE.fullmatch(session)
            and isinstance(epoch,str) and SESSION_RE.fullmatch(epoch),
            'Missing same-run session/homing declarations')
    supplied=manifest.get('frames')
    require(isinstance(supplied,list) and len(supplied)==4,
            'Exactly four fresh capture declarations required')
    frames={}
    seen=set()
    prior_time=None
    for label,row in zip(LABELS,supplied):
        require(isinstance(row,dict) and row.get('label')==label
                and row.get('tool')==manifest['tool']
                and row.get('session_id')==session
                and row.get('homing_epoch')==epoch,
                'Camera frames must have ordered poses, same tool/session/homing')
        pos=_xy(row.get('pose_mm'),'pose for '+label)
        require(max(abs(pos[i]-POSES[label][i]) for i in (0,1))<=.002,
                'Declared pose does not match original backlash waypoints')
        tick=row.get('captured_at_ms')
        require(type(tick) in (int,float) and math.isfinite(tick)
                and (prior_time is None or 20 <= tick-prior_time <= 90000),
                'Camera capture sequence has duplicate, stale or unordered times')
        prior_time=tick
        filename=row.get('image')
        require(filename not in seen,'Repeated image filename')
        seen.add(filename)
        frames[label]={'pose':pos,'image':filename,'time_ms':float(tick)}
    return commissioned_center,float(radius),frames,manifest['tool']


def replay_from_file(manifest_path, *, extractor=enumerate_untrusted_rims):
    """Offline review only. Never produces a print/recalibration permission."""
    manifest_path=Path(manifest_path)
    centre,radius,frames,tool=load_manifest(manifest_path)
    root=manifest_path.parent
    require(root.is_dir() and not root.is_symlink(),'Unsafe evidence folder')
    observed={}
    debug={}
    hashes=set()
    shape=None
    for label in LABELS:
        frame,digest=_read_image(root,frames[label]['image'])
        require(digest not in hashes,'Identical camera bytes reused across poses')
        hashes.add(digest)
        if shape is None: shape=frame.shape
        require(shape==frame.shape,'Camera resolution changed inside one run')
        candidates,detail=extractor(
            frame,label=label,commissioned_center_px=centre,
            commissioned_radius_px=radius)
        observed[label]=candidates
        debug[label]={
            'image_sha256':digest,
            'candidate_count':len(candidates),
            'camera_frame_shape':list(frame.shape),
            'declared_pose_mm':list(frames[label]['pose']),
            'captured_at_ms':frames[label]['time_ms'],
            'detector':detail,
        }
    report={
        'schema':1,
        'status':'UNVERIFIED_OFFLINE_IMAGE_REPLAY',
        'tool':tool,
        'images':debug,
        'printer_print_authorized':False,
        'saved_offsets_modified':False,
        'commissioning_modified':False,
        'important':'Operator-supplied pose declarations have NOT been verified by Klipper.',
    }
    try:
        matched=propose_motion_reacquisition(
            commissioned_center_px=centre,
            commissioned_radius_px=radius,
            frames=observed,
            verified_poses_mm={label:list(frames[label]['pose']) for label in LABELS})
        report['motion_correspondence']='PROVISIONAL_UNTRUSTED_POSES'
        report['provisional_match']=matched
    except ReacquisitionRefused as exc:
        report['motion_correspondence']='REFUSED'
        report['reason']=str(exc)
    return report
