"""Resumable QuickShelf collector. Run with python -m app.crawl."""
import argparse, concurrent.futures, contextlib, datetime, fcntl, json, math, os, random, sqlite3, threading, time, urllib.parse, urllib.request, urllib.error

DB='data/quickshelf.sqlite3'
BASE='http://127.0.0.1:8765'
DEFAULT_DAYS = tuple(f'2026-11-{day:02d}' for day in range(1, 15))
lock=threading.Lock()
next_slot=0.0

@contextlib.contextmanager
def db():
    c=sqlite3.connect(DB,timeout=30)
    try:
        c.execute('PRAGMA journal_mode=WAL'); c.execute('PRAGMA busy_timeout=30000')
        with c: yield c
    finally: c.close()

def setup():
    os.makedirs(os.path.dirname(DB) or '.', exist_ok=True)
    with db() as c:
        c.executescript('''CREATE TABLE IF NOT EXISTS stores(id TEXT PRIMARY KEY,name TEXT,city TEXT,lat REAL,lng REAL);
        CREATE TABLE IF NOT EXISTS keywords(keyword TEXT PRIMARY KEY,volume INTEGER);
        CREATE TABLE IF NOT EXISTS pages(store TEXT,keyword TEXT,day TEXT,page INTEGER,status TEXT,total INTEGER,has_next INTEGER,raw TEXT,error TEXT,attempts INTEGER DEFAULT 0,updated_at TEXT,PRIMARY KEY(store,keyword,day,page));
        CREATE TABLE IF NOT EXISTS results(store TEXT,keyword TEXT,day TEXT,page INTEGER,position INTEGER,product_id TEXT,title TEXT,brand TEXT,price REAL,mrp REAL,in_stock INTEGER,sponsored INTEGER,PRIMARY KEY(store,keyword,day,position));''')

def defer_requests(delay):
    global next_slot
    with lock:
        next_slot=max(next_slot,time.monotonic()+delay)

def wait_for_request():
    global next_slot
    while True:
        with lock:
            now=time.monotonic()
            wait=max(0,next_slot-now)
            if not wait:
                next_slot=now+.11
                return
        # Recheck after waking: another worker may have received a 429.
        time.sleep(wait)

def get(path,params=None,attempts=3,validator=None):
    url=BASE+path+('?' + urllib.parse.urlencode(params) if params else '')
    error='unknown'
    for attempt in range(attempts):
        wait_for_request()
        try:
            with urllib.request.urlopen(url,timeout=3) as r: response=json.load(r)
            if validator: validator(response)
            return response
        except (urllib.error.URLError,TimeoutError,ValueError,OSError) as e:
            error=str(e); delay=random.uniform(0,min(2,0.3*(2**attempt)))
            if isinstance(e,urllib.error.HTTPError) and e.code==429:
                try: retry_after=float((e.headers or {}).get('Retry-After','1'))
                except (ValueError,TypeError): retry_after=1
                if not math.isfinite(retry_after) or retry_after<0: retry_after=1
                defer_requests(retry_after)
            if isinstance(e,urllib.error.HTTPError): e.close()
            if attempt+1<attempts: time.sleep(delay)
    raise RuntimeError(error)

def validate(x,s,k,d,p):
    if type(p) is not int or not 1 <= p <= 3 or not isinstance(x,dict) or type(x.get('page')) is not int or any(x.get(a)!=v for a,v in [('store_id',s),('keyword',k),('day',d),('page',p)]): raise ValueError('response identity mismatch')
    total=x.get('total'); rows=x.get('results'); hn=x.get('has_next')
    if type(total)!=int or total<0 or total>24 or not isinstance(rows,list) or type(hn)!=bool: raise ValueError('missing or invalid total/results/has_next')
    expected=max(0,min(8,total-(p-1)*8))
    if len(rows)!=expected or hn!=(p*8<total): raise ValueError('inconsistent pagination or row count')
    for i,row in enumerate(rows):
        if not isinstance(row,dict) or type(row.get('position')) is not int or row['position']!=(p-1)*8+i+1 or not all(isinstance(row.get(key),str) and row[key].strip() for key in ('product_id','title','brand')) or not all(type(row.get(key)) in (int,float) and math.isfinite(row[key]) and row[key]>=0 for key in ('price','mrp')) or type(row.get('in_stock'))!=bool or type(row.get('sponsored'))!=bool: raise ValueError('invalid result row or position')
    if len({r['product_id'] for r in rows})!=len(rows): raise ValueError('duplicate products')

def collect(job):
    s,k,d,p=job; err=None; x=None
    try:
        x=get('/v1/search',dict(store=s,keyword=k,day=d,page=p),validator=lambda response: validate(response,s,k,d,p))
        validate(x,s,k,d,p)
    except (ValueError,RuntimeError) as e:
        err=str(e); x=None
    now=datetime.datetime.now(datetime.timezone.utc).isoformat()
    with db() as c:
        # Serialize the status check with the write so duplicate workers cannot
        # replace or downgrade an accepted page after their requests finish.
        c.execute('BEGIN IMMEDIATE')
        state=c.execute('SELECT status FROM pages WHERE store=? AND keyword=? AND day=? AND page=?',job).fetchone()
        if state is None: raise ValueError('Page was not scheduled')
        if state[0]=='ok': return True
        if x:
            prev=c.execute('SELECT total FROM pages WHERE store=? AND keyword=? AND day=? AND status="ok" AND page!=? LIMIT 1',(s,k,d,p)).fetchone()
            if prev and prev[0]!=x['total']: err='total differs between pages'; x=None
            if x:
                existing={r[0] for r in c.execute('SELECT product_id FROM results WHERE store=? AND keyword=? AND day=? AND page!=?',(s,k,d,p))}
                if any(row['product_id'] in existing for row in x['results']): err='duplicate product across pages'; x=None
        if x:
            c.execute('DELETE FROM results WHERE store=? AND keyword=? AND day=? AND page=?',(s,k,d,p))
            c.executemany('INSERT OR REPLACE INTO results VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',[(s,k,d,p,r['position'],r['product_id'],r['title'],r['brand'],r['price'],r['mrp'],int(r['in_stock']),int(r['sponsored'])) for r in x['results']])
            c.execute('UPDATE pages SET status="ok",total=?,has_next=?,raw=?,error=NULL,attempts=attempts+1,updated_at=? WHERE store=? AND keyword=? AND day=? AND page=?',(x['total'],int(x['has_next']),json.dumps(x),now,s,k,d,p))
            if x['has_next']: c.execute('INSERT OR IGNORE INTO pages(store,keyword,day,page,status) VALUES(?,?,?,?,"pending")',(s,k,d,p+1))
        else:
            c.execute('UPDATE pages SET status="failed",error=?,attempts=attempts+1,updated_at=? WHERE store=? AND keyword=? AND day=? AND page=?',(err,now,s,k,d,p))
    return bool(x)

def main():
    global BASE
    ap=argparse.ArgumentParser(); ap.add_argument('--base',default=BASE); ap.add_argument('--workers',type=int,default=8); ap.add_argument('--days',nargs='*',default=DEFAULT_DAYS); args=ap.parse_args()
    if args.workers < 1 or not args.days:
        ap.error('provide at least one day and a positive number of workers')
    try:
        for day in args.days: datetime.date.fromisoformat(day)
    except ValueError:
        ap.error('days must be ISO dates')
    BASE=args.base.rstrip('/'); setup()
    with open(DB + '.lock','w') as run_lock:
        try: fcntl.flock(run_lock,fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError: raise SystemExit('Another crawler is using this database')
        run(args)

def run(args):
    stores=get('/v1/stores')['stores']; kws=get('/v1/keywords')['keywords']
    if not stores or not kws or len({s['store_id'] for s in stores}) != len(stores) or len({k['keyword'] for k in kws}) != len(kws):
        raise ValueError('Invalid or duplicate metadata; crawl not scheduled')
    if any(not s.get('name') or not s.get('city') for s in stores) or any(not k.get('keyword') or type(k.get('monthly_searches')) is not int or k['monthly_searches'] < 0 for k in kws):
        raise ValueError('Invalid metadata; crawl not scheduled')
    with db() as c:
        previous_stores = {row[0]: tuple(row[1:]) for row in c.execute('SELECT id,name,city,lat,lng FROM stores')}
        previous_keywords = dict(c.execute('SELECT keyword,volume FROM keywords'))
        current_stores = {s['store_id']: (s['name'],s['city'],s['lat'],s['lng']) for s in stores}
        current_keywords = {k['keyword']:k['monthly_searches'] for k in kws}
        if previous_stores and (previous_stores != current_stores or previous_keywords != current_keywords):
            raise ValueError('Metadata changed since this database was created; use a new database to avoid mixing runs')
        c.executemany('INSERT OR REPLACE INTO stores VALUES(?,?,?,?,?)',[(s['store_id'],s['name'],s['city'],s['lat'],s['lng']) for s in stores]); c.executemany('INSERT OR REPLACE INTO keywords VALUES(?,?)',[(k['keyword'],k['monthly_searches']) for k in kws])
        c.executemany('INSERT OR IGNORE INTO pages(store,keyword,day,page,status) VALUES(?,?,?,1,"pending")',[(s['store_id'],k['keyword'],d) for d in args.days for s in stores for k in kws])
    # Failed pages get one fresh retry per invocation; dynamically discovered pages are included.
    seen=set(); done=0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        while True:
            with db() as c: jobs=[tuple(r) for r in c.execute('SELECT store,keyword,day,page FROM pages WHERE status != "ok" ORDER BY day,page,store,keyword') if tuple(r) not in seen]
            if not jobs: break
            seen.update(jobs)
            for ok in ex.map(collect,jobs):
                done+=1
                if done%100==0: print(f'Processed {done} pages this run',flush=True)
    with db() as c:
        statuses=c.execute('SELECT status,count(*) FROM pages GROUP BY status').fetchall()
    print('Page status:',statuses,flush=True)
    if any(status != 'ok' for status, count in statuses):
        raise SystemExit(1)
if __name__=='__main__': main()
