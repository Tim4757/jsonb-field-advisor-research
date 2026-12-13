"""Bundle source, results and the exact real-data snapshot without the cluster or venv."""
import json
import argparse
from pathlib import Path
import zipfile

ROOT=Path(__file__).resolve().parents[1]

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--extended',action='store_true')
    parser.add_argument('--submission',action='store_true')
    args=parser.parse_args()
    files=[]
    for folder in ['json_advisor','tests','results']:
        files.extend(p for p in (ROOT/folder).rglob('*') if p.is_file() and '__pycache__' not in p.parts)
    files += [ROOT/name for name in ['README.md','requirements.txt','build_json_report.py','.gitignore']]
    if args.extended or args.submission: files.append(ROOT/'extended_report_sections.py')
    if args.submission:
        files += [ROOT/'build_submission_report.py',ROOT/'submission_sections.py',ROOT/'supervisor_summary.md']
    files += [ROOT/'data'/name for name in ['manifest.json','openalex_works.jsonl.gz']]
    files += [ROOT/'output/pdf'/name for name in ['Almakaev_JSON_Report_2026_Final.pdf','Almakaev_JSON_Report_2026_Final.md']]
    if args.extended or args.submission:
        files += [ROOT/'output/pdf'/name for name in ['Almakaev_JSON_Report_2026_Extended.pdf','Almakaev_JSON_Report_2026_Extended.md']]
    if args.submission:
        files += [ROOT/'output/pdf'/name for name in ['Almakaev_JSON_Report_2026_Submission.pdf','Almakaev_JSON_Report_2026_Submission.md']]
    dest=ROOT/'output'/('Almakaev_JSON_Project_2026_Submission.zip' if args.submission else ('Almakaev_JSON_Project_2026_Extended.zip' if args.extended else 'Almakaev_JSON_Project_2026.zip'))
    with zipfile.ZipFile(dest,'w',compression=zipfile.ZIP_STORED) as z:
        for p in sorted(set(files)):
            z.write(p,str(p.relative_to(ROOT)))
    with zipfile.ZipFile(dest) as z:
        assert z.testzip() is None
        print(json.dumps({'archive':str(dest),'bytes':dest.stat().st_size,'files':len(z.infolist())}))

if __name__=='__main__':main()
