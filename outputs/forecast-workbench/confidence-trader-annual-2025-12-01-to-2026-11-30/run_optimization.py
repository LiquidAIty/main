# Entity: Trading
# Relationship: Resumes the bounded offline Count-policy and evolutionary study and publishes its saved research artifacts.

import argparse
import os
import subprocess
import time
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path

for variable in ('OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS'):
    os.environ[variable]='1'
import psutil

import annual_research
from annual_ablation import ROOT,SCOPE,save
import annual_replay
import optimization_runs as experiments
import evolve_frogtrader as evolution
import count_first
import economic_review
import fitness_audit


def stamp():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def pairwise_controls(specs):
    keys=('entry_sign','add_sign','exit_sign','target','authorization','add_vol')
    def pairs(row):
        p=row['policy']
        return {(a,p[a],b,p[b]) for i,a in enumerate(keys) for b in keys[i+1:]}
    remaining=sorted(specs,key=lambda r:r['id']); pairs_by_id={s['id']:pairs(s) for s in remaining}
    uncovered=set().union(*pairs_by_id.values()); chosen=[]
    while uncovered:
        pick=max(remaining,key=lambda r:len(uncovered.intersection(pairs_by_id[r['id']])))
        chosen.append(pick);uncovered-=pairs_by_id[pick['id']];remaining.remove(pick)
    return chosen,remaining


def research_manifest(workers, *, launched=False):
    controls=experiments.controls()
    phases=Counter(s['stage'] for s in controls)
    m=annual_research.read('optimization-manifest.json')
    m.update(expandedExecution='launched' if launched else 'design for owner review; expanded search not launched',
        priority='All 25 directional models and all three volatility models remain in the reference ensemble throughout optimization.',
        ablationSchedule='Suspended pending owner review of the optimization results and selection of individual trades. Previously completed receipts are retained.',
        controls=controls,controlCounts=dict(phases),controlBotMarketCount=len(SCOPE['botRoster'])*len(SCOPE['symbols']),
        trainingWindows=dict(R30='Up to 30 unique resolved targets. The annual reference begins cold.',
            T1='Immediately preceding calendar month of resolved observations.',
            T2='The target calendar month in the previous year, from compatible saved records.',
            T3='Twelve complete months preceding the target month.',
            T4='Recent and prior-year seasonal windows, equal mass to each disjoint stratum.',
            T5='Recent month, prior-year target month and remaining trailing-year observations form disjoint strata with equal mass. An unsupported stratum makes the estimate unavailable.',
            T6='Previous month plus any resolved observation on the exact anniversary of the target session. Each observed outcome enters the union once with the tested weighting. No substitute date on a holiday.',
            sample='Model-specific and Kronos-lead-specific. The common November 2026 test freezes training at 2026-10-30T20:00:00Z.',
            weighting='Compare uniform weights with 2^(-age/15) normalized within the selected sample or stratum.'),
        economicObjectives=dict(reference='First eligible executable action in each independent position; normalized economic benefits; existing support guard on adaptive exits.',
            robust='Among supported exit candidates, maximize the score with the strongest position removed.',
            plain='Independent experiment that ranks net benefit without the strongest-position support check.',
            volatilityLevel='Classify each forecast and subsequent realized variance against the earlier empirical tertiles of the last 30 resolved variances of that model. Grade level correctness separately from change correctness.',
            inverseSizing='Fit-weighted ratio of realized reference variance to forecast variance, each in its own model units. Inverse volatility uses the square root. Existing buying-power limits apply.',
            protection='Experimental completed-close trailing exit using the saved ATR and stopN with distance scaled by max(0,1+sV). Existing bot protections still operate.',
            sign='Positive V is contraction or low volatility. In C+sV a positive s makes expansion strengthen negative exit evidence. The separate volatility gate uses the selected sign as action support.'),
        evolution=dict(seed=evolution.SEED,initial='All 40 original strategies with original and training-selected common raw and adaptive Count setups, the verified Donchian Frog seed and six compatible crossover attempts.',
            breedingParents=evolution.PARENTS,offspringPerGeneration=evolution.OFFSPRING,maxGenerations=evolution.GENERATIONS,
            stop='Two unchanged Pareto front objective sets or the generation budget, whichever occurs first.',
            genes=['existing entry and exit components','supported lookbacks','opening allocation','ATR protection and risk sizing','the frozen shortlist of complete Count policies'],
            modelEnsemble='Locked at 25 directional plus 3 volatility. No ablation is launched.',
            folds=evolution.FOLDS,objectives=['account return','return on gross committed capital','maximum drawdown','positive-month frequency'],
            selection='Pareto fronts and crowding distance for breeding. Inspect local neighborhoods of the two most profitable training Pareto candidates in each family. Rank by neighborhood median, lower quartile, capital efficiency, and drawdown before freezing. Compute cost and Sharpe statistics are separate diagnostics.',
            caveat='This dataset was previously examined. Walk-forward results measure internal chronological performance; future paper outcomes are separate.'),
        resources=dict(extendedWorkers=workers,parallelTickers=1,newModelInference=0,brokerSubmissions=False),
        storage=dict(sqlite='annual-research.sqlite',workbook='confidence-trader-research.xlsx',notebook='annual-research.ipynb',
            policyReceipts='optimization/receipts',populations='evolution/<ticker>/<fold>/generation-*.json.gz',
            profiles='evolution/frogtrader-<ticker>.json',progress='optimization/research-progress.json'),
        plannedPolicyRows=len(controls)*len(SCOPE['botRoster'])*len(SCOPE['symbols']),
        countFirst=dict(cells=count_first.matrix(),totalRows=2400,reusedOrPreviouslyScheduled=1320,newRows=1080,
            ranking='Freeze a common baseline, raw and adaptive shortlist on earlier sessions. Compare total net P&L and matched improvements for every bot and market.'),
        statistics=dict(method='Bailey and López de Prado (2014), equations 1, 2, 8 and 9.',dailyRiskFreeRate=0,
            sharpeFrequency='Daily; annual display uses sqrt(252). Statistical inputs remain daily.',
            trialScope='All indexed attempts for the same ticker and return calendar. Identical semantic configuration and returns collapse to one trial. Exact return ties, eligible trials and total attempted trials are also reported.',
            sensitivity='Full trial count, number of distinct observed return paths, and correlation-adjusted effective count rounded up. The latter is an estimate for short, related series.',
            serialDependence='Lag-one return correlation and a supplementary 95% five-lag Bartlett HAC interval for daily Sharpe. Standard PSR/DSR does not correct serial dependence.'),
        nextStages=['Finish the running annual comparisons and publish the focused Count matrix.',
                    'Test isolated dimensions, the frozen November calibration, and pairwise-covering interactions.',
                    'Evaluate robust local regions, timing controls and cost stress. Evolve and validate each ticker after the common policies are selected.',
                    'Compare pinned switching with fixed strategies. Complete remaining interaction cases. Publish research profiles for review before paper execution.'])
    chosen,remaining=pairwise_controls([s for s in controls if s['stage']=='interactions'])
    m['pairwiseFirst']=[s['id'] for s in chosen];m['remainingInteractionCount']=len(remaining)
    m.pop('deferredExperiments',None)
    m['configurationCatalog']='The reference and isolated interventions plus unique listed interaction designs are scheduled. The evolutionary budget bounds the search over remaining multi-way gene combinations.'
    save(ROOT/'optimization-manifest.json',m)
    return controls


def node_path():
    override=os.environ.get('RESEARCH_WORKBOOK_NODE')
    if override: return override
    cached=Path.home()/'.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin/node.exe'
    if cached.is_file(): return str(cached)
    roots=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'WindowsApps'
    matches=sorted(roots.glob('OpenAI.CodexPrimaryRuntime.*/dependencies/node/bin/node.exe'),reverse=True)
    if matches: return str(matches[0])
    raise FileNotFoundError('Set RESEARCH_WORKBOOK_NODE to the bundled artifact-tool Node executable.')


def publish():
    import msvcrt
    directory=ROOT/'optimization';directory.mkdir(exist_ok=True)
    with (directory/'publication.lock').open('a+b') as lock:
        lock.seek(0)
        try: msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        except OSError: return False
        annual_research.main()
        try:
            subprocess.run([node_path(),str(ROOT/'export_workbook.mjs')],check=True,cwd=ROOT)
        except (subprocess.CalledProcessError,OSError) as exc:
            save(directory/'publication.json',dict(status='workbook_refresh_failed',at=stamp(),error=str(exc),sqlite='annual-research.sqlite'))
            return False
        save(directory/'publication.json',dict(status='published',at=stamp(),sqlite='annual-research.sqlite',workbook='confidence-trader-research.xlsx'))
        return True


def original_complete():
    report=annual_research.read('replay-progress.json')
    return (report.get('stage')=='complete' and report.get('phase')=='kronos' and
            report.get('completed')==report.get('expected')==len(annual_replay.KRONOS_MODES)*120 and
            all(set(annual_research.read(file).get('markets',{}))==set(SCOPE['symbols']) for file in
                ('annual-rankings.json','additive-volatility-rankings.json','kronos-comparison-rankings.json')))


def wait_for_original(parent_pid):
    if original_complete(): return
    process=None
    if parent_pid:
        try:
            candidate=psutil.Process(parent_pid)
            if any(Path(arg).name=='annual_replay.py' and (ROOT.name in arg or Path(candidate.cwd()).resolve()==ROOT)
                   for arg in candidate.cmdline()): process=candidate
        except psutil.NoSuchProcess:
            pass
    if process is not None:
        while True:
            try:
                process.wait(timeout=1800)
                break
            except psutil.TimeoutExpired:
                publish()
    if not original_complete():
        # Recover existing durable receipts, without rerunning completed arms. Refuse a second writer.
        for candidate in psutil.process_iter(['cmdline']):
            args=candidate.info['cmdline'] or []
            if any(ROOT.name in arg and Path(arg).name=='annual_replay.py' for arg in args):
                raise RuntimeError(f'Another annual replay is active with PID {candidate.pid}.')
        annual_replay.main()


def await_focus():
    shortlist=ROOT/'count-first'/'shortlist-review.json'
    if shortlist.exists(): return
    progress=annual_research.read('count-first/progress.json')
    if progress.get('pid'):
        try:
            owner=psutil.Process(progress['pid'])
            if any(Path(arg).name=='count_first.py' for arg in owner.cmdline()): owner.wait()
        except psutil.NoSuchProcess:
            pass
    if not shortlist.exists(): count_first.run(2)


def main(parent_pid, workers):
    if (ROOT/'optimization'/'exhaustive-stop.json').exists():
        raise SystemExit('Exhaustive sweeps are stopped. Use a bounded Quant study or --publish-only.')
    process=psutil.Process()
    available=process.cpu_affinity()
    process.cpu_affinity(available[:max(1,min(len(available)//2,6))])
    out=ROOT/'optimization'; out.mkdir(exist_ok=True)
    import msvcrt
    with (out/'research.lock').open('a+b') as lock:
        lock.seek(0)
        msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
        progress=out/'research-progress.json'
        def state(phase,**extra):
            save(progress,dict(pid=os.getpid(),phase=phase,updatedAt=stamp(),workers=workers,**extra))
        specs=research_manifest(workers,launched=True)
        assert all(not row['policy']['omit'] for row in specs)
        try:
            state('publishing_verified_results',ablation='suspended')
            if not (ROOT/'calibration'/'fitness-review.json').exists(): fitness_audit.main()
            if (ROOT/'annual-rankings.json').exists() and not (ROOT/'annual-leaders-and-trade-audit.json').exists(): economic_review.main()
            publish()
            state('waiting_for_existing_comparisons',annualPid=parent_pid)
            wait_for_original(parent_pid)
            if not (ROOT/'annual-leaders-and-trade-audit.json').exists(): economic_review.main()
            publish()
            last_refresh=time.monotonic()
            def checkpoint():
                nonlocal last_refresh
                if time.monotonic()-last_refresh>=1800:
                    publish()
                    last_refresh=time.monotonic()
            cover,remaining=pairwise_controls([r for r in specs if r['stage']=='interactions'])
            for phase in ('dimensions','calibration','pairwise','evolution','remaining_interactions'):
                state(phase)
                if phase=='evolution':
                    await_focus()
                    evolution.main()
                else:
                    rows=cover if phase=='pairwise' else remaining if phase=='remaining_interactions' else [r for r in specs if r['stage']==phase]
                    receipt=annual_research.read('optimization/'+phase+'-complete.json')
                    if receipt.get('status')!='complete' or receipt.get('completed')!=len(rows)*120:
                        experiments.run_controls(rows,phase,workers=workers,checkpoint=checkpoint)
                publish()
            state('complete',profiles=[f'evolution/frogtrader-{s}.json' for s in SCOPE['symbols']],
                  workbookStatus=annual_research.read('optimization/publication.json').get('status'))
        except BaseException as exc:
            state('failed',error=repr(exc))
            raise


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--after-pid',type=int)
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--manifest-only',action='store_true')
    parser.add_argument('--publish-only',action='store_true')
    args=parser.parse_args()
    allowed=max(1,min(6,len(psutil.Process().cpu_affinity())//2))
    num_workers=min(allowed,max(1,args.workers))
    if args.manifest_only: research_manifest(num_workers)
    elif args.publish_only: publish()
    else: main(args.after_pid,num_workers)
