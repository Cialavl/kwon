// This image exists for static inspection. Never enter the sample programs
// or execute their global initializers via the C++ runtime startup routine.
extern "C" __declspec(dllimport) void __stdcall ExitProcess(unsigned int);

extern "C" void kwon_reference_entry() noexcept
{
    ExitProcess(0);
}

// Resolve the CRT's retained startup object. The PE entry above bypasses it.
int main()
{
    return 0;
}
