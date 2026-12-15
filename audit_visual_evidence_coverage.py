from __future__ import annotations
import argparse, json, re
from pathlib import Path
from collections import Counter, defaultdict
from datetime import datetime, timezone

DEFAULT_PROJECT = Path(r'F:\AI_Workspace\Projects\HindiTeacherAI_RAG')
VISUAL_ROOT = Path('data/processed_documents/render_first_v2')
PROCESSED_ROOT = Path('data/processed')


def read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except Exception:
        return None


def page_from_path(path):
    for part in reversed(path.parts):
        m = re.search(r'page[_-]?(\d{1,5})', part, re.I)
        if m: return int(m.group(1))
    return None


def walk_regions(value):
    if isinstance(value, dict):
        if value.get('region_id') and any(k in value for k in ('crop_path','geometry','candidate_visual_role','region_sequence')):
            yield value
        for v in value.values(): yield from walk_regions(v)
    elif isinstance(value, list):
        for v in value: yield from walk_regions(v)


def key(doc, page, region):
    return (str(doc or ''), int(page) if page is not None else None, str(region or ''))


def collect_expected(project):
    root = project / VISUAL_ROOT
    found = {}
    if not root.exists(): return found
    for manifest in root.glob('DOC_*/visual_regions_v1/manifest.json'):
        doc = manifest.relative_to(root).parts[0]
        for rec in walk_regions(read_json(manifest)):
            rid = rec.get('region_id')
            if not rid: continue
            page = rec.get('pdf_page_number') or rec.get('page_number') or page_from_path(manifest)
            k = key(rec.get('document_id') or doc, page, rid)
            row = found.setdefault(k, {'document_id':k[0], 'pdf_page_number':k[1], 'region_id':k[2], 'manifest_path':str(manifest)})
            row.update({x:rec.get(x) for x in ('candidate_visual_role','crop_path','region_sequence','classification_is_heuristic') if x in rec})
    for analysis in root.glob('DOC_*/visual_region_analysis_v1/pages/page_*/*.analysis.json'):
        rec = read_json(analysis)
        if not isinstance(rec,dict): continue
        doc = rec.get('document_id') or analysis.relative_to(root).parts[0]
        page = rec.get('pdf_page_number') or rec.get('page_number') or page_from_path(analysis)
        rid = rec.get('region_id')
        if not rid:
            m = re.search(r'region_\d+_([0-9a-f]+)',analysis.stem,re.I); rid=m.group(1) if m else None
        if not rid: continue
        k=key(doc,page,rid); row=found.setdefault(k,{'document_id':k[0],'pdf_page_number':k[1],'region_id':k[2]})
        row['analysis_path']=str(analysis); row['analysis_status']=rec.get('status')
        row['candidate_visual_role']=row.get('candidate_visual_role') or rec.get('candidate_visual_role')
        row['crop_path']=row.get('crop_path') or rec.get('crop_path')
    for k,row in found.items():
        cp=row.get('crop_path')
        if cp:
            p=Path(str(cp)); p=p if p.is_absolute() else project/p
            row['crop_exists']=p.exists(); row['resolved_crop_path']=str(p)
        else:
            d,pn,rid=k; folder=root/d/'visual_regions_v1'/f'page_{(pn or 0):04d}'
            imgs=[p for p in folder.glob(f'region_*_{rid}.*') if p.suffix.lower() in ('.png','.jpg','.jpeg','.webp')]
            row['crop_exists']=bool(imgs); row['resolved_crop_path']=str(imgs[0]) if imgs else None
    return found


def collect_ocr(project):
    root=project/VISUAL_ROOT; out={}
    if not root.exists(): return out
    for p in root.glob('DOC_*/visual_region_ocr_v1/pages/page_*/*.ocr.json'):
        r=read_json(p)
        if not isinstance(r,dict) or not r.get('region_id'): continue
        k=key(r.get('document_id') or p.relative_to(root).parts[0],r.get('pdf_page_number') or page_from_path(p),r['region_id'])
        text=str(r.get('recognized_text') or '').strip()
        out[k]={'ocr_status':r.get('status'),'ocr_text_present':bool(text),'ocr_character_count':len(text),'ocr_path':str(p),'ocr_may_be_needed':r.get('ocr_may_be_needed')}
    return out


def collect_visual(project):
    root=project/PROCESSED_ROOT; out={}
    if not root.exists(): return out
    skip={'visual_region_ocr_v1','visual_region_analysis_v1','visual_regions_v1','visual_region_ocr_runs','cache'}
    for p in root.rglob('*.json'):
        if any(part in skip for part in p.parts): continue
        try:
            if p.stat().st_size>8_000_000: continue
        except OSError: continue
        r=read_json(p)
        if not isinstance(r,dict) or not isinstance(r.get('visual'),dict): continue
        if not r.get('document_id') or not r.get('region_id'): continue
        k=key(r.get('document_id'),r.get('pdf_page_number') or r.get('page_number') or page_from_path(p),r['region_id'])
        v=r['visual']; summary=str(v.get('visual_summary') or '').strip()
        def nlist(x): return len(x) if isinstance(x,list) else 0
        out[k]={'visual_status':r.get('status'),'visual_record_path':str(p),'visual_summary_present':bool(summary),'visual_summary_chars':len(summary),'objects_count':nlist(v.get('objects')),'labels_count':nlist(v.get('observed_labels')),'relationships_count':nlist(v.get('relationships')),'scientific_explanation_present':bool(str(v.get('scientific_explanation') or '').strip()),'uncertainties_count':nlist(v.get('uncertainties')),'vision_model':r.get('model'),'prompt_version':r.get('prompt_version')}
    return out


def main():
    ap=argparse.ArgumentParser(description='Read-only visual evidence coverage audit')
    ap.add_argument('--project',type=Path,default=DEFAULT_PROJECT); ap.add_argument('--output',type=Path)
    args=ap.parse_args(); project=args.project.resolve()
    if not project.exists(): print(f'ERROR: project folder not found: {project}'); return 2
    expected=collect_expected(project); ocr=collect_ocr(project); visual=collect_visual(project); rows=[]
    for k,b in sorted(expected.items(),key=lambda x:(x[0][0],x[0][1] or 0,x[0][2])):
        r=dict(b); r.update(ocr.get(k,{'ocr_status':'MISSING','ocr_text_present':False,'ocr_character_count':0,'ocr_path':None})); r.update(visual.get(k,{'visual_status':'MISSING','visual_record_path':None,'visual_summary_present':False,'visual_summary_chars':0,'objects_count':0,'labels_count':0,'relationships_count':0,'scientific_explanation_present':False,'uncertainties_count':0,'vision_model':None,'prompt_version':None}))
        if not r.get('crop_exists'): status='CROP_MISSING'
        elif r.get('visual_status')=='complete' and r.get('visual_summary_present'):
            status='COMPLETE_BUT_THIN_DESCRIPTION' if not r.get('objects_count') and not r.get('relationships_count') else 'VISUAL_DESCRIPTION_COMPLETE'
        elif r.get('visual_status')=='partial': status='VISUAL_DESCRIPTION_PARTIAL'
        else: status='NEEDS_VISUAL_DESCRIPTION'
        r['coverage_status']=status; r['ocr_state']='NOT_PROCESSED' if r.get('ocr_status')=='MISSING' else ('TEXT_FOUND' if r.get('ocr_text_present') else 'PROCESSED_NO_TEXT_OR_EMPTY'); rows.append(r)
    counts=Counter(r['coverage_status'] for r in rows); by_doc=defaultdict(Counter)
    for r in rows: by_doc[r['document_id']][r['coverage_status']]+=1
    report={'schema_version':'visual-evidence-coverage-audit-v1.0','created_at_utc':datetime.now(timezone.utc).isoformat(),'project_root':str(project),'expected_visual_regions':len(rows),'complete_visual_records':sum(r.get('visual_status')=='complete' for r in rows),'coverage_counts':dict(counts),'coverage_by_document':{d:dict(c) for d,c in sorted(by_doc.items())},'regions':rows,'notes':['Read-only: no OCR, visual evidence, corpus, or Qdrant data is modified.','Model-generated descriptions are interpretations and require quality review.','An OCR-empty region can still be an image-only diagram and must receive visual interpretation.','The audit counts region records discoverable from the known manifest/analysis layout.']}
    out=args.output or project/'data/processed/rag_v2/reports/visual_evidence_coverage_audit.json'; out.parent.mkdir(parents=True,exist_ok=True); out.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    print('========== VISUAL EVIDENCE COVERAGE AUDIT =========='); print('Expected regions:',len(rows)); print('Complete visual records:',report['complete_visual_records'])
    for s,n in sorted(counts.items()): print(f'{s}: {n}')
    print('Report:',out); print('No project data was changed.'); return 0

if __name__=='__main__': raise SystemExit(main())
