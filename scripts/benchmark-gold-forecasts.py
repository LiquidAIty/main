# Entity: Trading
# Relationship: Reads the immutable COMEX forecast benchmark as historical evidence.

import argparse
import gzip
import hashlib
import json
from pathlib import Path

FIXTURE = Path(__file__).with_name('fixtures') / 'gcz26-forecast-math-v1.json.gz'
FIXTURE_SHA256 = 'aad770688b6bbd12b19e90f3df55871ca03cfdd59f73269574f0059fbd187c76'


def load_fixture(path=FIXTURE):
    raw=gzip.decompress(path.read_bytes())
    if path.resolve()==FIXTURE.resolve() and hashlib.sha256(raw).hexdigest()!=FIXTURE_SHA256:
        raise ValueError('The frozen COMEX evidence differs from its recorded fingerprint.')
    return json.loads(raw)


def archive_report(fixture):
    return dict(
        contract=fixture['contract'],
        originalSchema=fixture['schema'],
        forecastIssues=len(fixture['issues']),
        modelSettings=len(fixture['models']),
        originalDerivedCountStatus='obsolete_archive_only',
        referenceScores=fixture['referenceScores'],
        referenceCount=fixture['referenceCount'],
    )


def main():
    cli=argparse.ArgumentParser(description='Read the archived COMEX forecast study.')
    cli.add_argument('--fixture',type=Path,default=FIXTURE)
    cli.add_argument('--output',type=Path)
    args=cli.parse_args()
    report=archive_report(load_fixture(args.fixture))
    encoded=json.dumps(report,indent=2)
    if args.output:
        args.output.write_text(encoded+'\n',encoding='utf8')
    else:
        print(encoded)


if __name__=='__main__':
    main()

