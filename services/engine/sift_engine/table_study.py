"""Notebook source for a bounded, reproducible description of tabular observations."""

from typing import Literal

from pydantic import Field

from sift_engine.research_tools import Tool


class TableSummary(Tool):
    table: str
    value_column: str
    group_by: str
    groups: list[str] = Field(max_length=8)
    time_column: str
    start: str
    end: str
    second_column: str
    operation: Literal[
        "count",
        "mean",
        "sum",
        "median",
        "min",
        "max",
        "first_last",
        "correlation",
        "insufficient",
    ]
    rationale: str = Field(min_length=1, max_length=500)


class TableReview(Tool):
    decision: Literal["accept", "inconclusive"]
    limitation: str = Field(min_length=1, max_length=500)


def resolve_groups(spec, profile, question=""):
    mentioned = profile.get("mentioned_groups", {})
    if spec.groups:
        desired = {g.casefold() for g in spec.groups}
        matches = [
            (col, labels)
            for col, labels in mentioned.items()
            if desired <= {g.casefold() for g in labels}
        ]
        if not matches:
            if not any(mentioned.values()) and not any(
                g.casefold() in question.casefold() for g in spec.groups
            ):
                # A model may copy example rows into an unqualified whole-table comparison.
                return spec.group_by, []
            raise ValueError(
                "The requested group labels do not occur together in a named grouping column."
            )
        col, labels = next(
            (match for match in matches if match[0] == spec.group_by), matches[0]
        )
        canonical = {g.casefold(): g for g in labels}
        return col, [canonical[g.casefold()] for g in spec.groups]
    return spec.group_by, []


TABLE_READER = """from pathlib import Path
import csv, json, math, statistics

def flatten(record, prefix=''):
    flat = {}
    for key, value in record.items():
        name = prefix + str(key)
        if isinstance(value, dict):
            flat.update(flatten(value, name+'.'))
        elif value is None or isinstance(value, (str, int, float, bool)):
            flat[name] = value
    return flat

def rows(path):
    suffix = path.suffix.lower()
    if suffix in {'.csv', '.tsv'}:
        with path.open(encoding='utf-8-sig', newline='') as f:
            yield from csv.DictReader(f, delimiter=chr(9) if suffix=='.tsv' else ',')
    elif suffix == '.json':
        with path.open(encoding='utf-8-sig') as f:
            doc=json.load(f)
        choices = [doc] + ([v for v in doc.values()] if isinstance(doc,dict) else doc if isinstance(doc,list) else [])
        arrays = [a for a in choices if isinstance(a,list) and a and isinstance(a[0],dict)]
        if arrays:
            for r in max(arrays,key=len):
                if isinstance(r,dict): yield flatten(r)
    elif suffix in {'.jsonl','.ndjson'}:
        with path.open(encoding='utf-8-sig') as f:
            for line in f:
                if line.strip():
                    value=json.loads(line)
                    if isinstance(value,dict): yield flatten(value)
"""

TABLE_PROFILE = (
    TABLE_READER
    + """
tables = []
for p in sorted(Path('.').rglob('*')):
    if not p.is_file() or p.suffix.lower() not in {'.csv','.tsv','.json','.jsonl','.ndjson'}: continue
    try:
        import re
        sample=[]; fields={}; total=0
        for row in rows(p):
            total+=1
            if total > 300000: break
            if not fields:
                fields={str(k):{'numeric':True, 'iso':True,'values':set(), 'mentioned':set(), 'nonempty':0} for k in list(row)[:32]}
            if len(sample)<2: sample.append({k:str(row.get(k,''))[:65] for k in fields})
            for k,f in fields.items():
                raw=row.get(k)
                if raw is None or str(raw).strip()=='':continue
                txt=str(raw).strip()
                f['nonempty']+=1
                try:
                    if not math.isfinite(float(raw)): f['numeric']=False
                except (TypeError,ValueError): f['numeric']=False
                if len(f['values'])<12: f['values'].add(txt[:120])
                if len(txt)>=2 and len(txt)<=70 and not txt.isdigit() and txt.casefold() in research_question.casefold():
                    # Short codes match literal uppercase tokens; English conjunctions,
                    # articles and prepositions are never categorical evidence.
                    code=txt.isupper() and txt.isalpha() and len(txt)<=5
                    stop={'and','in','is','no','or','on','it','an','of','as','at','the','for','to'}
                    if txt.casefold() not in stop and re.search(r'(?<!\\w)'+re.escape(txt)+r'(?!\\w)',research_question,0 if code else re.I):
                        f['mentioned'].add(txt)
                if f['iso'] and not re.fullmatch(r'\\d{4}-\\d{2}(?:-\\d{2}(?:[T ].*)?)?',txt):f['iso']=False
        if sample:
            numeric=[]; temporal=[]; groups={}; explicit={}; date_values={}
            for k,f in fields.items():
                if not f['nonempty']:continue
                if f['numeric']:numeric.append(k)
                if len(f['values'])>1 and (f['iso'] or
                        re.search(r'(^|[._ -])(year|date|timestamp|month|week|time|quarter|period)([._ -]|$)',k,re.I)):
                    temporal.append(k)
                    date_values[k]=sorted(v for v in f['values'] if v in research_question)
                if len(f['values'])>1 and (len(f['values'])<=8 or f['mentioned']):
                    groups[k]=sorted(f['values']) if len(f['values'])<=8 else []
                    if f['mentioned']:explicit[k]=sorted(f['mentioned'])[:8]
            tables.append({'path':p.as_posix(),'columns':list(fields),'numeric':numeric,'temporal':temporal,
                           'groups':groups,'mentioned_groups':explicit,'mentioned_dates':date_values,'sample_rows':sample})
    except (ValueError, UnicodeError, RecursionError, csv.Error):
        continue
    if len(tables)>=12:break
display({'application/json':{'tables_profiled':len(tables),'tables':tables}},raw=True)
"""
)

TABLE_COMPUTE = (
    TABLE_READER
    + """
from collections import defaultdict
def comparable(value):
    try: return (0,float(value))
    except (ValueError,TypeError): return (1,str(value).strip().casefold())
buckets=defaultdict(list)
wanted={str(group).strip().casefold():str(group) for group in spec['groups']}
seen=0
for row in rows(Path(spec['table'])):
    group=str(row.get(spec['group_by'],'All observations')).strip() if spec['group_by'] else 'All observations'
    if wanted:
        if group.casefold() not in wanted: continue
        group=wanted[group.casefold()]
    if not group: continue
    time=row.get(spec['time_column'],'') if spec['time_column'] else ''
    if spec['start'] and comparable(time) < comparable(spec['start']): continue
    if spec['end'] and comparable(time) > comparable(spec['end']): continue
    try:
        val=1.0 if spec['operation']=='count' else float(row[spec['value_column']])
        second=float(row[spec['second_column']]) if spec['operation']=='correlation' else 0.0
    except (ValueError,TypeError,KeyError): continue
    if not (math.isfinite(val) and math.isfinite(second)):continue
    buckets[group].append((time,val,second))
    seen+=1
    if len(buckets)>8:raise ValueError('Choose up to eight groups for a bounded comparison.')
    if seen>300000:raise ValueError('This table exceeds the row limit for the summary.')
if not buckets or (wanted and set(wanted.values()) != set(buckets)):
    raise ValueError('The requested rows or group labels were absent from the observed table.')
result={}
summaries={}
for group, observed in sorted(buckets.items()):
    if len(group)>38:raise ValueError('A grouping label exceeds the display limit.')
    key=group+' · '
    values=[r[1] for r in observed]
    result[key+'observations']=len(values)
    measure=spec['operation']
    if measure=='first_last':
        ordered=sorted(observed,key=lambda r:comparable(r[0]))
        first,last=ordered[0][0],ordered[-1][0]
        if first==last or not str(first).strip() or not str(last).strip():
            raise ValueError('A change measurement needs two distinct observed time points.')
        # Average repeat measurements at each endpoint. Display the actual observed time labels.
        v1=statistics.mean(r[1] for r in observed if r[0]==first)
        v2=statistics.mean(r[1] for r in observed if r[0]==last)
        result[key+'first ('+str(first)[:24]+')']=v1
        result[key+'last ('+str(last)[:24]+')']=v2
        value=v2-v1
        result[key+'change']=value
    elif measure=='correlation':
        if len(values)<2: raise ValueError('Correlation requires paired observations.')
        value=statistics.correlation(values,[r[2] for r in observed])
        result[key+'correlation']=value
    else:
        value={'count':len,'mean':statistics.mean,'sum':sum,'median':statistics.median,'min':min,'max':max}[measure](values)
        if measure!='count':result[key+measure]=value
    summaries[group]=value
if len(summaries)>=2:
    result['range across groups']=max(summaries.values())-min(summaries.values())
if len(summaries)==2:
    a,b=list(wanted.values()) if len(wanted)==2 else sorted(summaries)
    result[(a+' minus '+b)[:63]+' · difference']=summaries[a]-summaries[b]
display({'application/json': result},raw=True)
"""
)
