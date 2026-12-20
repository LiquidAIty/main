"""Local operator pairing for the existing authenticated ChatGPT endpoint."""
# Entity: Authentication
# Relationship: Matches one existing signed-in public account to explicit, revocable worktree permissions without logging tokens.
# Entity: MCP Host
# Relationship: Configures the optional private CodeForest provider independently of saved Project roles.
import argparse,json,os,sys,time
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'apps/python-models'))
from app.python_models.provider_config import ensure_env_loaded
ensure_env_loaded()
from app import mcp_auth, mcp_codeforest as gateway
from app.python_models import saved_cards

def main():
    parser=argparse.ArgumentParser(description="Bind one existing OAuth customer to exact local CodeForest repositories.")
    parser.add_argument('action',choices=['list','allow','revoke'])
    parser.add_argument('--account',help="Opaque identity shown by connection_status")
    parser.add_argument('--repository',action='append',default=[])
    parser.add_argument('--source',action='store_true')
    parser.add_argument('--messages',action='store_true')
    args=parser.parse_args()
    if not mcp_auth.OAUTH_ENFORCED:
        parser.error('OAuth must be enabled')
    directory=gateway.DIRECTORY
    config=directory/'access.json'
    entries=json.loads(config.read_text(encoding='utf8')) if config.exists() else {"version":1,"enabled":True,"accounts":{}}
    with saved_cards.connect_postgres() as db,db.cursor() as cursor:
        cursor.execute('SET TRANSACTION READ ONLY')
        cursor.execute("""SELECT g.subject FROM ag_catalog.external_identity_main_grant g
          JOIN ag_catalog.projects p ON p.id=g.project_id AND p.owner_user_id=g.user_id
          WHERE rtrim(g.issuer,'/')=%s""",(mcp_auth.AUTH0_ISSUER_URL.rstrip('/'),))
        keys={gateway.principal_key(mcp_auth.AUTH0_ISSUER_URL,x[0],mcp_auth.AUTH0_CLIENT_ID) for x in cursor.fetchall()}
    if args.action=='revoke':
        keys.update(entries['accounts'])
    repos={r['repositoryId']:r for r in json.loads((directory/'repositories.json').read_text(encoding='utf8')) if r['enabled']}
    if args.action=='list':
        for key in sorted(keys):
            print(key[:16],len(entries['accounts'].get(key,[])),'bindings')
        for rid,row in repos.items():
            print(rid,row['label'],row['mode'])
        return
    matches=[key for key in keys if key[:16]==args.account]
    if len(matches)!=1 or not args.repository:
        parser.error('Provide one exact account and at least one explicit repository')
    owner=matches[0]
    before=entries['accounts'].get(owner,[])
    target=set(args.repository)
    updated=[r for r in before if r['repositoryId'] not in target]
    if args.action=='allow':
        for rid in sorted(target):
            if rid not in repos or not (directory/(rid+'.token')).is_file():
                parser.error('Connect this repository locally first')
            if any(other!=owner and any(row['repositoryId']==rid for row in grants)
                   for other,grants in entries['accounts'].items()):
                parser.error('Use a separate worktree and agent for another account')
            r=repos[rid]
            permissions={'metadata.read','structure.read','docs.read','git.read','verification.read','graph.focus'}
            if args.source:
                permissions.add('source.read')
            if args.messages:
                if r['mode']!='development' or r['managed'] or not args.source:
                    parser.error('Messages require explicit source permission and an independent development worktree')
                permissions.update({'coding.read','coding.submit'})
            updated.append(dict(repositoryId=rid,enabled=True,validAfter=int(time.time())+1,
                management='builder' if r['managed'] else 'independent',permissions=sorted(permissions.intersection(r['scopes']))))
    entries['accounts'][owner]=updated
    temp=config.with_suffix('.new')
    with temp.open('x',encoding='utf8') as handle:
        json.dump(entries,handle,indent=2)
    os.replace(temp,config)
    print(len(updated),'active bindings. Reconnect the same plugin for new grants.')

if __name__=='__main__':
    main()
