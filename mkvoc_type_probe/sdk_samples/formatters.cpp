// Reach callbacks normally dispatched through a type-erased function pointer.
#ifndef KWON_SDK_PREAMBLE
#include <chrono>
#include <format>
#include <map>
#include <set>
#include <string>
#include <thread>
#include <tuple>
#include <vector>
using KwonElement = int;
using KwonChar = char;
#endif

namespace kwon_sdk {
template<class V, class Context, class Char>
void render(const V& value, Context& ctx, std::basic_format_parse_context<Char>& spec) {
    std::formatter<V, Char> formatter;
    (void)formatter.parse(spec);
    (void)formatter.format(value,ctx);
}

template<class Char, class Context>
void calendar(Context& ctx, std::basic_format_parse_context<Char>& spec) {
    namespace ch = std::chrono;
    ch::year y{2026};
    auto m = ch::March;
    auto d = ch::day{1};
    auto w = ch::Thursday;
    render(y,ctx,spec);
    render(m,ctx,spec);
    render(d,ctx,spec);
    render(w,ctx,spec);
    render(w[1],ctx,spec);
    render(w[ch::last],ctx,spec);
    render(m/d,ctx,spec);
    render(m/ch::last,ctx,spec);
    render(m/w[1],ctx,spec);
    render(m/w[ch::last],ctx,spec);
    render(y/m,ctx,spec);
    render(y/m/d,ctx,spec);
    render(y/m/ch::last,ctx,spec);
    render(y/m/w[1],ctx,spec);
    render(y/m/w[ch::last],ctx,spec);
    render(ch::milliseconds{12},ctx,spec);
    render(ch::duration<double>{0.25},ctx,spec);
    render(ch::hh_mm_ss{ch::milliseconds(12)},ctx,spec);
    render(ch::sys_seconds{},ctx,spec);
    render(ch::local_seconds{},ctx,spec);
    render(ch::utc_seconds{},ctx,spec);
    render(ch::tai_seconds{},ctx,spec);
    render(ch::gps_seconds{},ctx,spec);
    render(ch::zoned_time("UTC",ch::sys_seconds{}),ctx,spec);
}

void instantiate(std::format_context& narrow, std::wformat_context& wide) {
    std::format_parse_context spec("}");
    std::wformat_parse_context wspec(L"}");
    calendar(narrow,spec);
    calendar(wide,wspec);
    render(std::vector<int>{},narrow,spec);
    render(std::set<int>{},narrow,spec);
    render(std::map<int,int>{},narrow,spec);
    render(std::pair<int,int>{},narrow,spec);
    render(std::tuple<int,int,int>{},narrow,spec);
    render(std::thread::id{},narrow,spec);
    render(std::string{},narrow,spec);
    render(std::wstring{},wide,wspec);
    render(KwonElement{},narrow,spec);
    render(1.0,narrow,spec);
    render(true,narrow,spec);
    render(static_cast<const void*>(nullptr),narrow,spec);
}
}
