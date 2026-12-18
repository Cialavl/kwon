// Exercise stream traits, parsing, clock conversion and formatting with real buffers.
#ifndef KWON_SDK_PREAMBLE
#include <bitset>
#include <chrono>
#include <filesystem>
#include <format>
#include <fstream>
#include <regex>
#include <sstream>
#include <stacktrace>
#include <string>
using KwonChar = char;
#endif

namespace kwon_sdk {
void instantiate(std::istream& narrow, std::wistream& wide) {
    std::ws(narrow);
    std::ws(wide);
}

void instantiate(std::basic_string<KwonChar> text, const std::filesystem::path& path) {
    using C = KwonChar;
    std::basic_stringstream<C> io(text);
    C buf[32]{};
    std::bitset<130> bits(text, 0, 130, C('0'), C('1'));
    std::bitset<130> other(text.c_str(), text.size(), C('0'), C('1'));
    io >> std::ws >> buf >> bits;
    io << (bits ^ other);
    std::basic_ifstream<C> in(path);
    std::basic_ofstream<C> out(path);
    std::basic_fstream<C> rw(path);
    in.open(path);
    out.open(path);
    rw.open(path);
    std::basic_regex<C> expr(text, std::regex_constants::icase | std::regex_constants::collate);
    using It = std::basic_string<C>::const_iterator;
    std::match_results<It> result;
    if (std::regex_search(text.cbegin(), text.cend(), result, expr)) {
        io << result.format(text);
        (void) result[0].compare(result[1]);
        (void) result[0].compare(text.c_str());
    }
    std::regex_token_iterator<It> token(text.cbegin(), text.cend(), expr, {0, 1, -1});
    ++token;
    io << std::regex_replace(text, expr, text);
}

void instantiate(std::istream& in, std::ostream& out, std::chrono::sys_seconds utc_source) {
    using namespace std::chrono;
    auto utc = clock_cast<utc_clock>(utc_source);
    auto gps = clock_cast<gps_clock>(utc);
    auto tai = clock_cast<tai_clock>(gps);
    auto file = clock_cast<file_clock>(tai);
    auto sys = clock_cast<system_clock>(file);
    minutes zone{};
    std::string abbrev;
    from_stream(in, "%FT%T%Z%z", utc, &abbrev, &zone);
    in >> parse("%F %T %Z %z", sys, abbrev, zone);
    duration<double> t{};
    in >> parse("%T", t);
    out << floor<milliseconds>(t) << round<seconds>(sys) << abs(t);
    auto elapsed = duration_cast<milliseconds>(t);
    out << elapsed / seconds{2} << elapsed % minutes{3} << round<seconds>(elapsed);
    out << (seconds{1} < elapsed);
    out << std::format("{:%T} {:%Q%q} {:%F}", t, zone, utc_source);
    const auto info = current_zone()->get_info(sys);
    out << std::format("{:%Z %z}", info);
}

#ifdef __cpp_lib_stacktrace
std::string instantiate(std::stacktrace trace, std::stacktrace_entry frame) {
    trace = std::stacktrace::current();
    return std::format("{} {}", frame, trace);
}
#endif
} // namespace kwon_sdk
