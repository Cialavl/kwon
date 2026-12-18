"""Ask MSVC about the separate replacement headers absent from the main TU."""
import json
from pathlib import Path

from stl_reference import SPECIAL,OUT,save
from stl_native_browse import generate,ROOT
from msvc_browse import links


def main():
    allowed = {Path(f['path']) for f in json.loads((OUT/'manifest.json').read_bytes())['files']}
    summary = {}
    for name in SPECIAL:
        file = ROOT/(name+'.cpp')
        file.write_text('#include <'+name+'>\n',encoding='utf8')
        result = generate(file,name,[])
        data,counts = links(result,allowed)
        generate(file,name,['/U_CRT_SECURE_NO_WARNINGS','/U_CRT_NONSTDC_NO_WARNINGS'],preprocess=True)
        summary[name] = dict(records=counts,locations=len(data),
                             local=sum(p.name==name for p,l,c,w in data))
        print(name,summary[name]['local'],flush=True)
    save(ROOT/'alternate.json',summary)


if __name__=='__main__':
    main()
