#!/usr/bin/env python3
"""Domain Finder v3.0 — .com discovery for media and other brands.

Python 3.9+, standard library only. Runs serial, paced Verisign RDAP queries.
An RDAP 'not found' is NOT a registrar price, purchase guarantee, or trademark check.
Run `python DomainFinder.py --cli --help` for all CLI options.
"""
import argparse
import csv
import json
import random
import re
import sqlite3
import sys
import time
from collections import Counter
from contextlib import ExitStack, closing
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

VERSION = '3.0'
RDAP = 'https://rdap.verisign.com/com/v1/domain/'
MODES = ('media', 'abstract', 'blend', 'news', 'tech', 'cyber', 'coin', 'premium', 'mixed', 'custom', 'file')

def words(s):
    return tuple(dict.fromkeys(s.split()))

# Meaningful words, not arbitrary dictionary scraping. Different categories
# make the output less repetitive than a single fixed prefix/suffix generator.
IMAGE = words('''amber anchor arc atlas autumn bay beacon birch blue bold branch bridge brook
 canvas cedar chalk coast copper coral dawn delta drift dune earth echo ember fern field
 flame flint fog forge fox frame frost glass glen gold grain grove harbor hawk hazel hill
 horizon ink iron island ivory jade kite lake lantern lark leaf light lime linen maple
 marble meadow mint moon moss north oak ocean olive onyx orbit otter owl pine plum prism
 quartz rain reed ridge river robin rose sail sand sea seed shade shore sky slate snow
 solar spark spring star steel stone storm strand sun swift teal tide timber torch trail
 valley wave west wheat willow wind wing wood wren''')
EDITORIAL = words('''angle archive article atlas beat board book bulletin chronicle column compass
 context corner cue daily desk detail digest edition editor essay field file focus folio frame
 front gaze guide headline index insight journal lens letter library log look magazine margin
 media memo note observer outlook overview page panel paper perspective point post press
 pulse reader record report review scene scope scroll section sketch source story subject
 summary view voice weekly window word''')
IDEAS = words('''accord acumen aim air angle approach arc balance basis beam bend breadth bridge
 canvas center chapter circuit clarity clue code compass connection core course craft current
 dawn depth detail direction discovery edge element essence eye field focus fold force form
 frame frontier fuse glance glimpse ground growth horizon idea insight intersection key
 knowledge landmark layer lens level lift link logic map matter measure moment motion
 nerve network nexus note outlook path pattern perspective pivot place point pulse quest
 reach realm reason reflection relay ridge rise route scene scope sense shape shift sight
 spark span sphere step stream stride summit surface thread threshold trace trail turn
 vantage vector vision vista wave weave width witness wonder''')
ADJECTIVES = words('''able active actual ahead alert awake bold brave brisk calm candid central
 clear clever close common concise constant crisp curious deep direct early earnest equal
 exact fair fast firm first focused fresh full future gentle good grand honest keen kind
 lucid main modern natural neat new next nimble noble open original plain prime prompt
 public quiet quick rare ready real rich right sharp simple smart solid sound steady still
 straight strong sure swift thoughtful timely true vivid warm wide wise''')
TECH = words('''algorithm analog atom binary byte chip circuit cloud code compute core data
 digital engine fiber flux frame grid kernel logic machine matrix mesh model network node
 optic orbit pixel platform quantum radar relay robot rocket sensor server silicon software
 stack stream system terminal transistor vector vertex virtual web''')
CYBER = words('''alert breach cipher code defense digital firewall guard incident packet
 patch privacy risk scan secure shield signal threat trace trust vault watch''')
NEWS_WORDS = words('''news press daily journal report review bulletin post wire media desk''')
# Compact pronounceable chunks; not a promise that every coinage is a word.
COIN_HEADS = words('''al am an ar av bel ben bren cal cam car cen cor dal dan del den dor el
 em en er fal fen fin fol gal gar gen hal har hel il im in ir jan kel ken lan len lin lor
 lum mar mel mer mil mon nal nel ner nor ol om on or pal pen per ran rel ren rin rol ron
 sal sel sen sol tal tel ten ter tor ul um un val ven ver vin vol wel zen''')
COIN_TAILS = words('''abel acen adel alin alis amen anel anor aren aris arol aven avis elin
 elis elon emar enel enis enor eren eris eron etal evel evin ilan ilen ilis iman inel ines
 inor irel iren isel isen ivan olen olis omar omel onel onis oram oren oris osen oval ulen
 umen unel ural uren vela vella vell veno vera vero vita''')
# Strongly undesirable fragments in generated brands only. File mode can
# deliberately look up any valid .com label.
BANNED = ('fuck', 'shit', 'porn', 'cunt', 'kike', 'rape', 'nazi', 'faggot', 'dick', 'xxx')
LABEL = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$')

@dataclass(frozen=True)
class Candidate:
    name: str
    mode: str
    score: int

@dataclass(frozen=True)
class Result:
    status: str
    detail: str
    attempts: int = 1
    stop: bool = False


def normalize(value):
    s = value.strip().lower()
    if s.endswith('.com'):
        s = s[:-4]
    if not LABEL.fullmatch(s):
        raise ValueError(f'Invalid .com name: {value!r}')
    return s


def name_score(s, mode):
    # A simple naming heuristic, NOT a brand appraisal or trademark score.
    n = len(s)
    score = 95 - max(0, 7-n)*3 - max(0, n-10)*3
    if mode in ('coin', 'premium'):
        score -= 7
    if re.search(r'(.)\1\1|[^aeiouy]{5,}|[aeiou]{4,}', s):
        score -= 20
    if re.search(r'\d|-', s):
        score -= 15
    if mode in ('news', 'tech', 'cyber'):
        score -= 3  # mildly favor a broad editorial brand
    return max(0, min(100, score))


def acceptable(s, lo, hi, exclude):
    return (lo <= len(s) <= hi and s.isalpha() and s.isascii()
            and not any(b in s for b in BANNED + exclude)
            and not re.search(r'(.)\1\1', s))


def pairs(left, right):
    for a in left:
        for b in right:
            if a != b and a not in b and b not in a:
                yield a+b


def pool(mode, keywords=()):
    if mode == 'media':
        yield from pairs(IMAGE, EDITORIAL)
        yield from pairs(ADJECTIVES, EDITORIAL)
        yield from pairs(EDITORIAL, IDEAS)
    elif mode == 'abstract':
        yield from pairs(IMAGE, IDEAS)
        yield from pairs(ADJECTIVES, IDEAS)
        yield from pairs(IDEAS, IMAGE)
    elif mode == 'blend':
        yield from pairs(IMAGE, IMAGE)
        yield from pairs(IMAGE, IDEAS)
        yield from pairs(ADJECTIVES, IMAGE)
    elif mode == 'news':
        yield from pairs(IMAGE+ADJECTIVES+IDEAS, NEWS_WORDS)
        yield from pairs(NEWS_WORDS, IMAGE+IDEAS)
    elif mode == 'tech':
        yield from pairs(TECH, EDITORIAL+IDEAS)
        yield from pairs(IMAGE+ADJECTIVES, TECH)
    elif mode == 'cyber':
        yield from pairs(CYBER, EDITORIAL+IDEAS)
        yield from pairs(IMAGE+ADJECTIVES, CYBER)
    elif mode in ('coin', 'premium'):
        yield from pairs(COIN_HEADS, COIN_TAILS)
        if mode == 'coin':
            yield from pairs(COIN_HEADS, ('a','e','i','o','u','an','en','in','on','or','el','al'))
    elif mode == 'custom':
        vocabulary = tuple(dict.fromkeys(IMAGE+EDITORIAL+IDEAS+ADJECTIVES+TECH+CYBER))
        yield from pairs(keywords, vocabulary)
        yield from pairs(vocabulary, keywords)
        yield from pairs(keywords, keywords)


def generate(mode, count, seed, lo, hi, exclude, keywords, skip):
    rng = random.Random(seed)
    modes = ('media','abstract','blend','news','tech','cyber','coin','premium') if mode == 'mixed' else (mode,)
    buckets, seen = [], set(skip)
    # Curated finite pools; never spin indefinitely when exhausted.
    for m in modes:
        candidates = set(pool(m, keywords))
        bucket = []
        for s in sorted(candidates):
            if s not in seen and acceptable(s, lo, hi, exclude):
                if m == 'premium' and not 5 <= len(s) <= 8:
                    continue
                bucket.append(Candidate(s, m, name_score(s, m)))
                seen.add(s)
        rng.shuffle(bucket)
        bucket.sort(key=lambda c: c.score, reverse=True)
        buckets.append(iter(bucket))
    result = []
    while len(result) < count and buckets:
        remaining = []
        for bucket in buckets:
            if len(result) >= count:
                break
            item = next(bucket, None)
            if item is not None:
                result.append(item)
                remaining.append(bucket)
        buckets = remaining
    return result


def read_names(path):
    out = []
    for value in re.split(r'[,;\s]+', Path(path).read_text(encoding='utf-8-sig')):
        if value:
            out.append(normalize(value))
    return list(dict.fromkeys(out))


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def init_history(db):
    db.execute('''CREATE TABLE IF NOT EXISTS domains (
        name TEXT PRIMARY KEY, status TEXT NOT NULL, checked_utc TEXT NOT NULL,
        detail TEXT NOT NULL, mode TEXT NOT NULL, score INTEGER NOT NULL)''')
    db.commit()


def cached_names(db):
    return {r[0] for r in db.execute("SELECT name FROM domains WHERE status IN ('unregistered','registered')")}


def save_history(db, c, result, stamp):
    db.execute('''INSERT INTO domains VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(name) DO UPDATE SET status=excluded.status,
        checked_utc=excluded.checked_utc, detail=excluded.detail,
        mode=excluded.mode, score=excluded.score''',
        (c.name, result.status, stamp, result.detail, c.mode, c.score))
    db.commit()


def retry_after(headers):
    raw = headers.get('Retry-After', '') if headers else ''
    if not raw:
        return 0
    try:
        return max(0, float(raw))
    except ValueError:
        try:
            dt = parsedate_to_datetime(raw)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return max(0, (dt-datetime.now(timezone.utc)).total_seconds())
        except (ValueError, TypeError, OverflowError):
            return 0


def payload(response):
    try:
        obj = json.loads(response.read(1024*1024).decode('utf-8'))
        return obj if isinstance(obj, dict) else {}
    except (ValueError, UnicodeError, OSError):
        return {}


def correct_url(response, domain):
    u = urlsplit(response.geturl())
    return (u.scheme == 'https' and u.hostname == 'rdap.verisign.com'
            and u.path.lower().rstrip('/') == '/com/v1/domain/'+domain)


class RDAPClient:
    def __init__(self, delay=1.0, timeout=15, retries=2, max_wait=120):
        self.delay = delay
        self.timeout = timeout
        self.retries = retries
        self.max_wait = max_wait
        self.next_request = 0.0

    def pace(self):
        wait = self.next_request-time.monotonic()
        if wait > 0:
            time.sleep(wait)
        self.next_request = time.monotonic()+self.delay

    def check(self, name):
        domain = name+'.com'
        req = Request(RDAP+domain, headers={
            'User-Agent': 'PersonalDomainFinder/3.0', 'Accept': 'application/rdap+json, application/json'})
        for attempt in range(1, self.retries+2):
            self.pace()
            retry_wait = 0
            transient = False
            stop = False
            try:
                with urlopen(req, timeout=self.timeout) as r:
                    obj = payload(r)
                    if (r.status == 200 and correct_url(r, domain)
                        and str(obj.get('ldhName','')).lower() == domain
                        and obj.get('objectClassName') == 'domain'):
                        return Result('registered', 'RDAP 200: domain record', attempt)
                    detail = f'Unexpected RDAP response: HTTP {r.status}'
            except HTTPError as e:
                with closing(e):
                    code = e.code
                    retry_wait = retry_after(e.headers)
                    if code == 404:
                        # RFC 7480 section 5.3 permits an empty 404 body.
                        # Accept it only at the exact authoritative registry URL.
                        # Nonempty, unexpected bodies remain unknown.
                        try:
                            raw = e.read(1024 * 1024)
                            if correct_url(e, domain):
                                if not raw.strip():
                                    return Result('unregistered', 'RDAP 404: empty registry response', attempt)
                                try:
                                    obj = json.loads(raw.decode('utf-8'))
                                except (ValueError, UnicodeError):
                                    obj = None
                                if isinstance(obj, dict) and obj.get('errorCode') == 404:
                                    return Result('unregistered', 'RDAP 404: domain not found', attempt)
                            detail = 'HTTP 404: unexpected body or registry URL; manual check needed'
                        except (OSError, ValueError) as err:
                            detail = f'HTTP 404: could not inspect response ({type(err).__name__})'
                    else:
                        detail = f'HTTP {code}'
                    transient = code in (408, 429, 500, 502, 503, 504)
                    stop = code in (401, 403, 429, 503)
                    if code == 429:
                        retry_wait = max(retry_wait, 30)
            except (URLError, TimeoutError, OSError) as e:
                detail = f'Network error: {type(e).__name__}: {e}'
                transient = True
            if not transient or attempt > self.retries:
                return Result('unknown', detail, attempt, stop)
            wait = max(2**attempt, retry_wait)
            if wait > self.max_wait:
                return Result('unknown', f'{detail}; server requested {wait:.0f}s wait; stopped', attempt, True)
            print(f'  Retry {attempt}/{self.retries} in {wait:.0f}s: {domain} ({detail})', flush=True)
            self.next_request = max(self.next_request, time.monotonic()+wait)
        raise RuntimeError('Unreachable retry state')


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--version', action='version', version=VERSION)
    p.add_argument('--mode', choices=MODES, default='media')
    p.add_argument('--count', type=int, default=300, help='Maximum new generated candidates (file mode: all input names).')
    p.add_argument('--min-length', type=int, default=5)
    p.add_argument('--max-length', type=int, default=13)
    p.add_argument('--seed', type=int, help='Repeatable generation order.')
    p.add_argument('--keywords', default='', help='Comma-separated keywords for custom mode.')
    p.add_argument('--exclude', default='', help='Comma-separated fragments to omit from generated names.')
    p.add_argument('--infile', type=Path, help='Text list for file mode; commas or whitespace supported.')
    p.add_argument('--skip-file', type=Path, action='append', default=[], help='Skip names from an old results file; repeatable.')
    p.add_argument('--history', type=Path, default=Path('domain_history.sqlite3'))
    p.add_argument('--recheck', action='store_true', help='Ignore cached registered/unregistered results.')
    p.add_argument('--results-dir', type=Path, default=Path('domain_results'))
    p.add_argument('--out', type=Path, help='Optional additional available-only text export; must not already exist.')
    p.add_argument('--delay', type=float, default=1.0, help='Minimum seconds between request starts; at least 1.')
    p.add_argument('--timeout', type=float, default=15.0)
    p.add_argument('--retries', type=int, default=2, help='Extra attempts on transient errors.')
    p.add_argument('--max-wait', type=float, default=120.0, help='Stop instead of retrying sooner than a longer server wait.')
    p.add_argument('--dry-run', action='store_true', help='Print candidates only; no network or new files.')
    return p


def main(argv=None):
    p = parser()
    a = p.parse_args(argv)
    if not 1 <= a.count <= 100000 or not 1 <= a.min_length <= a.max_length <= 63:
        p.error('Count must be 1–100000 and lengths must be 1–63 in order.')
    if a.delay < 1 or a.timeout <= 0 or not 0 <= a.retries <= 5 or a.max_wait < 0:
        p.error('Use delay >= 1, positive timeout, 0–5 retries, and nonnegative max-wait.')
    keywords = tuple(dict.fromkeys(w.strip().lower() for w in a.keywords.split(',') if w.strip()))
    exclude = tuple(w.strip().lower() for w in a.exclude.split(',') if w.strip())
    if a.mode == 'custom' and (not keywords or any(not re.fullmatch('[a-z]+', w) for w in keywords)):
        p.error('Custom mode needs alphabetic --keywords, e.g. paper,news,hub.')
    if a.mode == 'file' and not a.infile:
        p.error('--infile is required for file mode.')
    if not a.dry_run and a.out and a.out.exists():
        p.error(f'{a.out} already exists; choose a new --out or omit it to preserve old results.')
    skip = set()
    try:
        for path in a.skip_file:
            skip.update(read_names(path))
        if not a.recheck and a.history.exists():
            with closing(sqlite3.connect(a.history.resolve().as_uri()+'?mode=ro', uri=True)) as db:
                skip.update(cached_names(db))
        if a.mode == 'file':
            candidates = [Candidate(n, 'file', name_score(n,'file')) for n in read_names(a.infile) if n not in skip]
        else:
            candidates = generate(a.mode, a.count, a.seed, a.min_length, a.max_length, exclude, keywords, skip)
    except (ValueError, OSError, sqlite3.Error) as e:
        p.error(str(e))
    if a.dry_run:
        for c in candidates:
            print(c.name+'.com')
        print(f'{len(candidates)} candidates; no network requests.', file=sys.stderr)
        return 0
    if not candidates:
        print('No new candidates. Try another mode, wider lengths, or --recheck.')
        return 0
    if a.mode != 'file' and len(candidates) < a.count:
        print(f'Pool exhausted: {len(candidates)} new candidates of {a.count} requested.')
    run = a.results_dir / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    run.mkdir(parents=True, exist_ok=False)
    a.history.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    client = RDAPClient(a.delay, a.timeout, a.retries, a.max_wait)
    consecutive_unknown = 0
    interrupted = False
    stopped = False
    print(f'Checking {len(candidates)} .com candidates | mode={a.mode} | results={run}', flush=True)
    # Save the entire planned batch before network I/O; pending.txt records
    # names not completed if a run is stopped, including Ctrl+C.
    (run/'candidates.txt').write_text(''.join(c.name+'.com\n' for c in candidates), encoding='utf-8')
    completed = set()
    try:
        with ExitStack() as stack:
            db = stack.enter_context(closing(sqlite3.connect(a.history)))
            init_history(db)
            handles = {status: stack.enter_context((run/filename).open('w',encoding='utf-8', buffering=1))
                       for status, filename in [('unregistered','available.txt'),('registered','registered.txt'),('unknown','unknown.txt')]}
            extra = None
            if a.out:
                a.out.parent.mkdir(parents=True, exist_ok=True)
                extra = stack.enter_context(a.out.open('x',encoding='utf-8', buffering=1))
            table = stack.enter_context((run/'results.csv').open('w', newline='', encoding='utf-8', buffering=1))
            writer = csv.writer(table)
            writer.writerow(['domain','status','naming_heuristic','mode','checked_utc','attempts','detail'])
            for i, c in enumerate(candidates, 1):
                result = client.check(c.name)
                stamp = utc_now()
                domain = c.name+'.com'
                handles[result.status].write(domain+'\n')
                if extra and result.status == 'unregistered':
                    extra.write(domain+'\n')
                writer.writerow([domain,result.status,c.score,c.mode,stamp,result.attempts,result.detail])
                table.flush()
                save_history(db,c,result,stamp)
                completed.add(c.name)
                counts[result.status] += 1
                print(f'[{i}/{len(candidates)}] {domain:25s} {result.status.upper():13s} '
                      f'| unregistered={counts["unregistered"]} unknown={counts["unknown"]}', flush=True)
                consecutive_unknown = consecutive_unknown+1 if result.status == 'unknown' else 0
                if result.stop or consecutive_unknown >= 3:
                    print('Stopping early: registry restriction or repeated unknown responses. Resume later.', flush=True)
                    stopped = True
                    break
    except KeyboardInterrupt:
        interrupted = True
        print('\nInterrupted; completed results were saved.', flush=True)
    finally:
        (run/'pending.txt').write_text(''.join(c.name+'.com\n' for c in candidates if c.name not in completed), encoding='utf-8')
    print(f'\nCompleted: {len(completed)}/{len(candidates)} | Unregistered: {counts["unregistered"]} '
          f'| Registered: {counts["registered"]} | Unknown: {counts["unknown"]} | Pending: {len(candidates)-len(completed)}')
    print(f'Results folder: {run.resolve()}')
    print('Confirm registration and renewal prices at a registrar; screen trademarks and existing brands separately.')
    return 130 if interrupted else (2 if stopped else 0)


# Desktop interface (standard-library Tkinter).
import os
import queue
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import webbrowser
import shutil
import math

APP_VERSION = '3.0'
BASE = Path(__file__).resolve().parent
STATUS_NAMES = {'unregistered':'Unregistered', 'registered':'Registered', 'unknown':'Unknown'}

class SearchCancelled(Exception):
    pass

class DesktopRDAP(RDAPClient):
    def __init__(self, cancel, **kwargs):
        super().__init__(**kwargs)
        self.cancel = cancel
    def pace(self):
        if self.cancel.wait(max(0, self.next_request-time.monotonic())):
            raise SearchCancelled()
        self.next_request = time.monotonic()+self.delay


def prepare_candidates(config):
    skip = set()
    for path in config['skip_files']:
        skip.update(read_names(path))
    history = config['history']
    if not config['recheck'] and history.exists():
        with closing(sqlite3.connect(history.resolve().as_uri()+'?mode=ro', uri=True)) as db:
            skip.update(cached_names(db))
    mode = config['mode']
    if mode == 'file':
        return [Candidate(n, 'file', name_score(n,'file')) for n in config['names'] if n not in skip]
    return generate(mode, config['count'], config['seed'], config['lo'], config['hi'], config['exclude'], config['keywords'], skip)


def run_search(config, cancel, emit, client_factory=DesktopRDAP):
    """Worker thread: no Tk calls. Persist each completed result before emitting it."""
    run = None
    candidates = []
    completed = set()
    counts = Counter()
    reason = 'Finished'
    error = None
    try:
        candidates = prepare_candidates(config)
        emit('planned', len(candidates))
        if not candidates:
            reason = 'No new candidates. Try another mode or wider lengths.'
            return
        if config['mode'] != 'file' and len(candidates) < config['count']:
            emit('log', f'Pool exhausted: {len(candidates):,} new candidates of {config["count"]:,} requested.')
        if config['preview']:
            for c in candidates:
                if cancel.is_set():
                    reason = 'Preview stopped'
                    break
                emit('preview', c)
                completed.add(c.name)
            return
        if cancel.is_set():
            reason = 'Stopped before checking'
            return
        run = config['results_dir'] / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
        run.mkdir(parents=True, exist_ok=False)
        config['history'].parent.mkdir(parents=True, exist_ok=True)
        (run/'candidates.txt').write_text(''.join(c.name+'.com\n' for c in candidates), encoding='utf-8')
        emit('folder', str(run))
        client = client_factory(cancel, delay=config['delay'], timeout=config['timeout'], retries=config['retries'], max_wait=config['max_wait'])
        consecutive_unknown = 0
        with ExitStack() as stack:
            db = stack.enter_context(closing(sqlite3.connect(config['history'])))
            init_history(db)
            handles = {s:stack.enter_context((run/f).open('w',encoding='utf-8',buffering=1)) for s,f in [('unregistered','available.txt'),('registered','registered.txt'),('unknown','unknown.txt')]}
            table = stack.enter_context((run/'results.csv').open('w',newline='',encoding='utf-8',buffering=1))
            writer = csv.writer(table)
            writer.writerow(['domain','status','naming_heuristic','mode','checked_utc','attempts','detail'])
            for c in candidates:
                if cancel.is_set():
                    reason = 'Stopped by user'
                    break
                emit('current', c.name+'.com')
                result = client.check(c.name)
                stamp = utc_now()
                save_history(db,c,result,stamp)
                handles[result.status].write(c.name+'.com\n')
                handles[result.status].flush()
                writer.writerow([c.name+'.com',result.status,c.score,c.mode,stamp,result.attempts,result.detail])
                table.flush()
                completed.add(c.name)
                counts[result.status] += 1
                emit('result',(c,result,stamp))
                consecutive_unknown = consecutive_unknown+1 if result.status == 'unknown' else 0
                if result.stop or consecutive_unknown >= 3:
                    reason = 'Paused: registry restriction or 3 consecutive unknown responses. Resume later.'
                    break
    except SearchCancelled:
        reason = 'Stopped by user'
    except Exception as exc:
        reason = 'Search failed'
        error = f'{type(exc).__name__}: {exc}'
    finally:
        if run is not None:
            try:
                (run/'pending.txt').write_text(''.join(c.name+'.com\n' for c in candidates if c.name not in completed), encoding='utf-8')
            except OSError as exc:
                error = f'Could not save pending file: {exc}'
        emit('done', (reason, error, len(completed), len(candidates), dict(counts)))


class DomainApp:
    def __init__(self, root):
        self.root = root
        root.title('Domain Finder 3.0 | Windows Desktop')
        root.geometry('1180x770')
        root.minsize(900,650)
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.running = False
        self.close_when_done = False
        self.rows = []
        self.folder = None
        self.total = 0
        self.counts = Counter()
        self.settings_path = BASE/'domain_finder_settings.json'
        defaults = dict(mode='media', count='1000', lo='6', hi='12', keywords='news,hub,press', exclude='veri,dispatch,breach', delay='1.5', timeout='15', retries='2', max_wait='120', seed='', history=str(BASE/'domain_history.sqlite3'), results_dir=str(BASE/'domain_results'), infile='', skip_files='', recheck=False, preview=False)
        try:
            loaded = json.loads(self.settings_path.read_text(encoding='utf-8'))
            defaults.update({k:v for k,v in loaded.items() if k in defaults and isinstance(v,type(defaults[k]))})
        except (OSError,ValueError,AttributeError):
            pass
        self.vars = {k:(tk.BooleanVar(value=v) if isinstance(v,bool) else tk.StringVar(value=v)) for k,v in defaults.items()}
        self.filter = tk.StringVar(value='Unregistered')
        self.query = tk.StringVar()
        self.status = tk.StringVar(value='Ready. Choose a mode and start a search.')
        self.summary = tk.StringVar(value='0 checked   |   0 unregistered   |   0 registered   |   0 unknown')
        self.progress_text = tk.StringVar(value='0 / 0')
        self.build()
        self.root.protocol('WM_DELETE_WINDOW',self.close)
        self.root.after(70,self.poll)

    def build(self):
        style = ttk.Style(self.root)
        if 'vista' in style.theme_names(): style.theme_use('vista')
        style.configure('Title.TLabel',font=('Segoe UI',21,'bold'))
        style.configure('Subtitle.TLabel',font=('Segoe UI',10))
        style.configure('Treeview',rowheight=25)
        outer=ttk.Frame(self.root,padding=14); outer.pack(fill='both',expand=True)
        ttk.Label(outer,text='Domain Finder',style='Title.TLabel').pack(anchor='w')
        ttk.Label(outer,text='Find unregistered .com names • Registry lookup only — verify price and trademarks separately.',style='Subtitle.TLabel').pack(anchor='w',pady=(0,12))
        panes=ttk.Panedwindow(outer,orient='horizontal'); panes.pack(fill='both',expand=True)
        left=ttk.Frame(panes,padding=(0,0,10,0),width=335); right=ttk.Frame(panes)
        panes.add(left,weight=0); panes.add(right,weight=1)
        tabs=ttk.Notebook(left); tabs.pack(fill='both',expand=True)
        search=ttk.Frame(tabs,padding=10); advanced=ttk.Frame(tabs,padding=10); files=ttk.Frame(tabs,padding=10)
        tabs.add(search,text='Search'); tabs.add(advanced,text='Advanced'); tabs.add(files,text='Files')
        self.config_widgets=[]
        def field(parent,label,key,values=None,browse=None):
            ttk.Label(parent,text=label).pack(anchor='w',pady=(5,2))
            line=ttk.Frame(parent); line.pack(fill='x')
            if values:
                widget=ttk.Combobox(line,textvariable=self.vars[key],values=values,state='readonly')
            else:
                widget=ttk.Entry(line,textvariable=self.vars[key])
            widget.pack(side='left',fill='x',expand=True)
            self.config_widgets.append((widget,'readonly' if values else 'normal'))
            if browse:
                btn=ttk.Button(line,text='Browse',command=browse); btn.pack(side='right',padx=(4,0)); self.config_widgets.append((btn,'normal'))
            return widget
        self.mode_widget=field(search,'Naming mode','mode',MODES)
        field(search,'Maximum candidates','count')
        field(search,'Minimum name length','lo'); field(search,'Maximum name length','hi')
        field(search,'Custom keywords (comma-separated)','keywords')
        field(search,'Excluded fragments (comma-separated)','exclude')
        ttk.Label(search,text='Keywords apply to custom mode. Length excludes .com.\nFile mode checks all imported names.',wraplength=280,justify='left').pack(anchor='w',pady=(6,4))
        for k,label in [('preview','Preview only (no network requests)'),('recheck','Recheck previously resolved domains')]:
            w=ttk.Checkbutton(search,text=label,variable=self.vars[k]); w.pack(anchor='w',pady=3); self.config_widgets.append((w,'normal'))
        field(advanced,'Seconds between request starts (≥ 1)','delay')
        field(advanced,'Request timeout (seconds)','timeout')
        field(advanced,'Extra retries (0–5)','retries')
        field(advanced,'Maximum server retry wait (seconds)','max_wait')
        field(advanced,'Random seed (optional)','seed')
        ttk.Label(advanced,text='Lookups run sequentially and respect registry retry delays. Stop may wait for the current network request to finish.',wraplength=280).pack(anchor='w',pady=10)
        field(files,'Input TXT list (file mode)','infile',browse=self.browse_input)
        field(files,'Skip files (separate paths with ;)','skip_files',browse=self.browse_skip)
        field(files,'History database','history',browse=self.browse_history)
        field(files,'Results directory','results_dir',browse=self.browse_results)
        ttk.Label(files,text='Use the existing history database to avoid repeating searches. Each live run creates a new results folder.',wraplength=280).pack(anchor='w',pady=8)
        ttk.Button(files,text='Load unknown / pending list',command=self.load_resume).pack(fill='x',pady=4)
        ttk.Button(left,text='Save preferences',command=self.save_settings).pack(fill='x',pady=(8,3))
        buttons=ttk.Frame(left); buttons.pack(fill='x',pady=3)
        self.start_button=ttk.Button(buttons,text='Start search',command=self.start); self.start_button.pack(side='left',fill='x',expand=True)
        self.stop_button=ttk.Button(buttons,text='Stop',command=self.stop,state='disabled'); self.stop_button.pack(side='left',fill='x',expand=True,padx=(6,0))
        ttk.Label(right,textvariable=self.summary,font=('Segoe UI',10,'bold')).pack(anchor='w',pady=(0,5))
        progressline=ttk.Frame(right); progressline.pack(fill='x')
        self.progress=ttk.Progressbar(progressline,mode='determinate',maximum=1); self.progress.pack(side='left',fill='x',expand=True)
        ttk.Label(progressline,textvariable=self.progress_text).pack(side='right',padx=(8,0))
        filters=ttk.Frame(right); filters.pack(fill='x',pady=8)
        ttk.Label(filters,text='Show:').pack(side='left')
        filter_box=ttk.Combobox(filters,state='readonly',textvariable=self.filter,values=['Unregistered','All','Registered','Unknown','Preview'],width=14); filter_box.pack(side='left',padx=(5,12)); filter_box.bind('<<ComboboxSelected>>',lambda e:self.refresh())
        ttk.Label(filters,text='Find:').pack(side='left'); ttk.Entry(filters,textvariable=self.query,width=18).pack(side='left',fill='x',expand=True,padx=5)
        self.query.trace_add('write',lambda *args:self.refresh())
        tableframe=ttk.Frame(right); tableframe.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(tableframe,columns=('domain','status','score','mode','detail'),show='headings',selectmode='extended')
        for key,label,width in [('domain','Domain',170),('status','Status',105),('score','Score*',55),('mode','Mode',75),('detail','Registry detail',300)]:
            self.tree.heading(key,text=label,command=lambda k=key:self.sort(k)); self.tree.column(key,width=width,minwidth=45,stretch=key in ('domain','detail'))
        self.tree.tag_configure('unregistered',foreground='#176537'); self.tree.tag_configure('unknown',foreground='#9a5c00')
        ys=ttk.Scrollbar(tableframe,orient='vertical',command=self.tree.yview); xs=ttk.Scrollbar(tableframe,orient='horizontal',command=self.tree.xview)
        self.tree.configure(yscrollcommand=ys.set,xscrollcommand=xs.set)
        self.tree.grid(row=0,column=0,sticky='nsew'); ys.grid(row=0,column=1,sticky='ns'); xs.grid(row=1,column=0,sticky='ew'); tableframe.rowconfigure(0,weight=1); tableframe.columnconfigure(0,weight=1)
        action=ttk.Frame(right); action.pack(fill='x',pady=7)
        ttk.Button(action,text='Copy unregistered',command=self.copy_available).pack(side='left')
        ttk.Button(action,text='Copy selected',command=self.copy_selected).pack(side='left',padx=4)
        ttk.Button(action,text='Export visible',command=self.export_visible).pack(side='left',padx=4)
        ttk.Button(action,text='Open results',command=self.open_folder).pack(side='left',padx=4)
        ttk.Button(action,text='Registrar',command=lambda:webbrowser.open('https://www.namecheap.com/domains/bulk-domain-search/')).pack(side='left',padx=4)
        ttk.Label(right,text='* Score is a naming heuristic, not a brand appraisal or trademark check.').pack(anchor='w')
        self.log=tk.Text(right,height=5,wrap='word',state='disabled',font=('Consolas',9)); self.log.pack(fill='x',pady=(6,0))
        ttk.Label(outer,textvariable=self.status,wraplength=1050).pack(anchor='w',pady=(8,0))
        ttk.Separator(outer,orient='horizontal').pack(fill='x',pady=(8,4))
        ttk.Label(outer,text='Coded by Okan Tiktas',font=('Segoe UI',9,'italic')).pack(anchor='e')

    def browse_input(self):
        p=filedialog.askopenfilename(filetypes=[('Text lists','*.txt'),('All files','*.*')]);
        if p: self.vars['infile'].set(p); self.vars['mode'].set('file')
    def browse_skip(self):
        paths=filedialog.askopenfilenames(filetypes=[('Text lists','*.txt'),('All files','*.*')]);
        if paths: self.vars['skip_files'].set(';'.join(paths))
    def browse_history(self):
        p=filedialog.asksaveasfilename(defaultextension='.sqlite3',filetypes=[('SQLite database','*.sqlite3'),('All files','*.*')],confirmoverwrite=False)
        if p: self.vars['history'].set(p)
    def browse_results(self):
        p=filedialog.askdirectory();
        if p: self.vars['results_dir'].set(p)
    def load_resume(self):
        if self.running: return
        p=filedialog.askopenfilename(initialdir=str(self.folder or BASE),filetypes=[('Text lists','*.txt'),('All files','*.*')])
        if p: self.vars['infile'].set(p); self.vars['mode'].set('file'); self.vars['recheck'].set(True)
    def save_settings(self, quiet=False):
        try:
            self.settings_path.write_text(json.dumps({k:v.get() for k,v in self.vars.items()},indent=2),encoding='utf-8')
            if not quiet: self.status.set('Preferences saved.')
        except OSError as e:
            if not quiet: messagebox.showerror('Cannot save settings',str(e))
    def config(self):
        v={k:x.get() for k,x in self.vars.items()}
        mode=v['mode']; count=int(v['count']); lo=int(v['lo']); hi=int(v['hi']); delay=float(v['delay']); timeout=float(v['timeout']); retries=int(v['retries']); max_wait=float(v['max_wait'])
        if mode not in MODES or not 1<=count<=100000 or not 1<=lo<=hi<=63: raise ValueError('Count must be 1–100,000 and lengths must be 1–63 in order.')
        if not all(math.isfinite(x) for x in (delay,timeout,max_wait)) or delay<1 or timeout<=0 or not 0<=retries<=5 or max_wait<0: raise ValueError('Delay ≥ 1, positive timeout, 0–5 retries and nonnegative max wait required.')
        kw=tuple(dict.fromkeys(w.strip().lower() for w in v['keywords'].split(',') if w.strip()))
        if mode=='custom' and (not kw or any(not re.fullmatch('[a-z]+',w) for w in kw)): raise ValueError('Custom mode requires alphabetic keywords separated by commas.')
        if not v['history'].strip() or not v['results_dir'].strip(): raise ValueError('History and results paths are required.')
        names=[]
        if mode=='file':
            if not v['infile'].strip(): raise ValueError('Select an input file in the Files tab.')
            names=read_names(v['infile'])
        return dict(mode=mode,count=count,lo=lo,hi=hi,delay=delay,timeout=timeout,retries=retries,max_wait=max_wait,seed=int(v['seed']) if v['seed'].strip() else None,keywords=kw,exclude=tuple(w.strip().lower() for w in v['exclude'].split(',') if w.strip()),history=Path(v['history']).expanduser(),results_dir=Path(v['results_dir']).expanduser(),skip_files=[Path(p.strip()) for p in v['skip_files'].split(';') if p.strip()],names=names,recheck=v['recheck'],preview=v['preview'])
    def start(self):
        if self.running: return
        try: cfg=self.config()
        except (ValueError,OSError) as e: messagebox.showerror('Invalid settings',str(e)); return
        self.save_settings(quiet=True); self.rows=[]; self.counts=Counter(); self.total=0; self.folder=None; self.cancel.clear(); self.running=True
        self.filter.set('Preview' if cfg['preview'] else 'Unregistered'); self.query.set(''); self.refresh(); self.update_progress(); self.status.set('Preparing candidate pool…')
        self.set_controls(True); self.append_log('Starting '+cfg['mode']+' search.')
        threading.Thread(target=run_search,args=(cfg,self.cancel,lambda k,v:self.events.put((k,v))),daemon=True).start()
    def set_controls(self,busy):
        self.start_button.configure(state='disabled' if busy else 'normal'); self.stop_button.configure(state='normal' if busy else 'disabled')
        for w,normal in self.config_widgets: w.configure(state='disabled' if busy else normal)
    def stop(self):
        self.cancel.set(); self.stop_button.configure(state='disabled'); self.status.set('Stopping safely; waiting for current request if necessary…')
    def append_log(self,msg):
        self.log.configure(state='normal'); self.log.insert('end',str(msg)+'\n'); self.log.see('end'); self.log.configure(state='disabled')
    def matches(self,row):
        f=self.filter.get(); q=self.query.get().strip().lower()
        return (f=='All' or row[1].lower()==f.lower()) and (not q or q in row[0].lower())
    def add_row(self,row):
        self.rows.append(row)
        if self.matches(row): self.tree.insert('', 'end',values=row,tags=(row[1].lower(),))
    def refresh(self):
        children=self.tree.get_children()
        if children: self.tree.delete(*children)
        for row in self.rows:
            if self.matches(row): self.tree.insert('', 'end',values=row,tags=(row[1].lower(),))
    def sort(self,key):
        keys=['domain','status','score','mode','detail']; i=keys.index(key)
        reverse=getattr(self,'sort_key',None)==key and not getattr(self,'sort_reverse',False)
        self.sort_key=key; self.sort_reverse=reverse; self.rows.sort(key=lambda x:x[i] if i==2 else str(x[i]).lower(),reverse=reverse); self.refresh()
    def update_progress(self):
        n=len(self.rows); self.progress.configure(maximum=max(1,self.total),value=n); self.progress_text.set(f'{n:,} / {self.total:,}')
        self.summary.set(f'{n:,} processed   |   {self.counts["unregistered"]:,} unregistered   |   {self.counts["registered"]:,} registered   |   {self.counts["unknown"]:,} unknown')
    def poll(self):
        for _ in range(300):
            try: k,v=self.events.get_nowait()
            except queue.Empty: break
            if k=='planned': self.total=v; self.update_progress()
            elif k=='folder': self.folder=Path(v); self.append_log('Results: '+v)
            elif k=='log': self.append_log(v)
            elif k=='current':
                if not self.cancel.is_set(): self.status.set('Checking '+v)
            elif k=='preview': self.add_row((v.name+'.com','Preview',v.score,v.mode,'No network lookup')); self.update_progress()
            elif k=='result':
                c,r,stamp=v; self.counts[r.status]+=1; self.add_row((c.name+'.com',STATUS_NAMES[r.status],c.score,c.mode,r.detail)); self.update_progress()
            elif k=='done':
                reason,error,n,total,counts=v; self.running=False; self.set_controls(False); self.status.set(f'{reason} — {n:,}/{total:,} processed.'); self.append_log(self.status.get())
                if error: self.append_log(error); messagebox.showerror('Search error',error)
                if self.close_when_done: self.root.destroy(); return
        self.root.after(70,self.poll)
    def copy(self,values):
        if not values: self.status.set('Nothing to copy.'); return
        self.root.clipboard_clear(); self.root.clipboard_append('\n'.join(values)); self.status.set(f'Copied {len(values):,} domain names.')
    def copy_available(self): self.copy([r[0] for r in self.rows if r[1]=='Unregistered'])
    def copy_selected(self): self.copy([self.tree.item(i,'values')[0] for i in self.tree.selection()])
    def export_visible(self):
        rows=[r for r in self.rows if self.matches(r)]
        if not rows: self.status.set('No visible results to export.'); return
        p=filedialog.asksaveasfilename(defaultextension='.txt',filetypes=[('Text domains','*.txt'),('CSV table','*.csv')])
        if not p: return
        try:
            if Path(p).suffix.lower()=='.csv':
                with open(p,'w',newline='',encoding='utf-8-sig') as f:
                    w=csv.writer(f); w.writerow(['domain','status','naming_heuristic','mode','detail']); w.writerows(rows)
            else: Path(p).write_text(''.join(r[0]+'\n' for r in rows),encoding='utf-8')
            self.status.set(f'Exported {len(rows):,} names to {p}')
        except OSError as e: messagebox.showerror('Export failed',str(e))
    def open_folder(self):
        folder=self.folder or Path(self.vars['results_dir'].get())
        if not folder.exists(): self.status.set('No results folder yet.'); return
        if os.name=='nt': os.startfile(str(folder.resolve()))
        else: webbrowser.open(folder.resolve().as_uri())
    def close(self):
        if self.running:
            if messagebox.askyesno('Search running','Stop the search, save results and close?'):
                self.close_when_done=True; self.stop()
        else: self.save_settings(quiet=True); self.root.destroy()


def launch():
    root=tk.Tk(); DomainApp(root); root.mainloop()

if __name__=='__main__':
    if '--cli' in sys.argv:
        sys.exit(main([a for a in sys.argv[1:] if a!='--cli']))
    launch()
