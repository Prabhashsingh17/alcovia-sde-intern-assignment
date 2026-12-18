from pathlib import Path
from urllib.request import urlopen
import json
base='https://raw.githubusercontent.com/gaurav-alcovia/sde-intern-take-home/main/data/'
root=Path(__file__).resolve().parent/'data'
root.mkdir(exist_ok=True)
for name in 'students parents coaches roadmaps sessions progress_logs faqs meta sample_calls'.split():
    with urlopen(base+name+'.json',timeout=30) as response: raw=response.read()
    json.loads(raw)
    (root/(name+'.json')).write_bytes(raw)
    print(name,'downloaded')
