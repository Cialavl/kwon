"""Additional holdouts. Parse raw headers and alternate element and stream types."""
import argparse
from build_std_witness import collect,export
from stl_reference import source,OUT,save

if __name__=='__main__':
    cli = argparse.ArgumentParser()
    cli.add_argument('--output',default='instances.json')
    args = cli.parse_args()
    data = collect([('short','wchar_t'),('unsigned int','char')],fresh=source())
    save(OUT/'audit'/args.output,export(data))
