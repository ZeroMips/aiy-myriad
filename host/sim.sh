#!/bin/bash
# sim.sh NET IMG OUT : NET.blob/.meta on the host
python3 - "$@" <<'P'
import pickle,subprocess,sys
n,i,o=sys.argv[1:]; m=pickle.load(open(n+'.meta','rb')); open(n+'.tab','wb').write(m['table'])
sys.exit(subprocess.call(['build/sim',n+'.blob',hex(m['blob']),n+'.tab',hex(m['tab']),i,hex(m['prog']),str(m['n']),o]))
P
