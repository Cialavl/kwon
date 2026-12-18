'use strict';
// Read-only MSVC STL/UCRT gap probes for P1467R9/P0533R9. These document
// external-library behavior; failures here are expected and are not frontend
// regressions.
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict');
const clang=process.env.KWON_CLANG || path.resolve(__dirname,'../../build/dev/native/clangd/bin/clang.exe');
const root=path.resolve(__dirname,'../../build/dev/native/p3');
const dir=fs.mkdtempSync(path.join(root,'p1467-gaps-'));
const cases=[
 ['traits-false','#include <type_traits>\nstatic_assert(std::is_floating_point_v<_Float16>);',/static assertion failed/],
 ['limits-default','#include <limits>\nstatic_assert(std::numeric_limits<_Float16>::is_specialized);',/static assertion failed/],
 ['complex-unspecified','#include <complex>\nstd::complex<_Float16> z{1.0f16,2.0f16};',/STL4037|unspecified/],
 ['format-unavailable','#include <format>\nstd::string f(_Float16 x){return std::format("{}",x);}',/deleted|no member named 'parse'/],
 ['cmath-ambiguous','#include <cmath>\n_Float16 f(_Float16 x){return std::sqrt(x);}',/call to 'sqrt' is ambiguous/],
 ['charconv-ambiguous','#include <charconv>\nstd::to_chars_result f(char*b,char*e,_Float16 x){return std::to_chars(b,e,x);}',/call to 'to_chars' is ambiguous/],
 ['ostream-ambiguous','#include <ostream>\nstd::ostream& f(std::ostream&o,_Float16 x){return o<<x;}',/overloaded operator '<<' is ambiguous/],
 ['p0533-floor-not-constexpr','#include <cmath>\nconstexpr double f(){return std::floor(1.0);}\nstatic_assert(f()==1.0);',/constexpr|constant expression|not a constant expression/],
];
try{
 for(const [name,source,pattern] of cases){
  const file=path.join(dir,name+'.cpp'); fs.writeFileSync(file,source);
  const r=cp.spawnSync(clang,['-std=c++23','-fsyntax-only',file],{encoding:'utf8'});
  const out=(r.stdout||'')+(r.stderr||'');
  if(name==='complex-unspecified') assert.equal(r.status,0,'complex probe only documents an unspecified warning');
  else assert.notEqual(r.status,0,name+' should be rejected/unsupported by current MSVC STL/UCRT');
  assert.match(out,pattern,name+' diagnostic changed; re-audit library support');
  console.log('PASS gap '+name);
 }
 console.log('PASS P1467/P0533 external library gap probes ('+cases.length+')');
}finally{fs.rmSync(dir,{recursive:true,force:true});}
