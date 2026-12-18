"""Generate the local Visual Studio project, or incrementally build its single image."""
import argparse
from pathlib import Path
import sys
from xml.sax.saxutils import escape

from corpus import OUT,FIXED,put,samples,extract
from native import compile_corpus
from link_samples import link


def project():
    script = Path(__file__).resolve()
    command = escape(f'"{sys.executable}" -E -s -B -X utf8 "{script}" build')
    items = '\n'.join(f'    <ClCompile Include="llvm\\{key}.cpp" />' for key in samples())
    xml = f'''<?xml version="1.0" encoding="utf-8"?>
<Project DefaultTargets="Build" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <ItemGroup Label="ProjectConfigurations">
    <ProjectConfiguration Include="Release|x64">
      <Configuration>Release</Configuration>
      <Platform>x64</Platform>
    </ProjectConfiguration>
  </ItemGroup>
  <PropertyGroup Label="Globals">
    <ProjectGuid>{{172C748B-5F26-4B8E-BA7F-2B2B921BB793}}</ProjectGuid>
    <Keyword>MakeFileProj</Keyword>
    <WindowsTargetPlatformVersion>10.0.26100.0</WindowsTargetPlatformVersion>
  </PropertyGroup>
  <Import Project="$(VCTargetsPath)\\Microsoft.Cpp.Default.props" />
  <PropertyGroup Label="Configuration">
    <ConfigurationType>Makefile</ConfigurationType>
    <PlatformToolset>v145</PlatformToolset>
  </PropertyGroup>
  <Import Project="$(VCTargetsPath)\\Microsoft.Cpp.props" />
  <PropertyGroup>
    <NMakeBuildCommandLine>{command}</NMakeBuildCommandLine>
    <NMakeOutput>{escape(str(OUT/'kwon-cppreference.exe'))}</NMakeOutput>
    <AdditionalOptions>/std:c++23 /utf-8 /Zc:preprocessor /permissive-</AdditionalOptions>
    <OutDir>{escape(str(OUT))}\\</OutDir>
    <IntDir>{escape(str(OUT/'vs-intermediate'))}\\</IntDir>
  </PropertyGroup>
  <ItemGroup>
{items}
    <ClCompile Include="entry.cpp" />
    <None Include="manifest.json" />
    <None Include="compile_commands.json" />
  </ItemGroup>
  <Import Project="$(VCTargetsPath)\\Microsoft.Cpp.targets" />
</Project>
'''
    put(FIXED/'KwonCppReference.vcxproj',xml.encode('utf8'))


def build():
    compile_corpus()
    link()


def analyze():
    from analyze import run
    from controls import check
    from report import report
    from corpus import source
    run({key:source(key) for key in samples()},OUT/'analysis.json')
    check()
    report()


def grammar():
    from check_grammar import check
    from grammar_corpus import run
    from report import report
    check()
    run()
    report()


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['prepare','project','build','analyze','grammar'])
    action = parser.parse_args().action
    if action=='prepare':
        extract()
        project()
    else:
        {'project':project,'build':build,'analyze':analyze,'grammar':grammar}[action]()
