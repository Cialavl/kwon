"""Alternative instantiations for the source audit, without using the SDK PCH."""
from build_std_paths import generate
from stl_reference import OUT

if __name__=='__main__':
    folder = OUT/'msbrowse'
    generate([('long','wchar_t'),('unsigned long long','char')],
             folder/'raw',folder/'paths.json',fresh=True)
