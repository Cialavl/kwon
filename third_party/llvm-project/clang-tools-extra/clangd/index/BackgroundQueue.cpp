//===-- BackgroundQueue.cpp - Task queue for background index -------------===//
//
// Part of the LLVM Project, under the Apache License v2.0 with LLVM Exceptions.
// See https://llvm.org/LICENSE.txt for license information.
// SPDX-License-Identifier: Apache-2.0 WITH LLVM-exception
//
//===----------------------------------------------------------------------===//

#include "index/Background.h"
#include "support/Logger.h"
#include <optional>
#ifdef _WIN32
#include "llvm/Support/Windows/WindowsSupport.h"
#endif

namespace clang {
namespace clangd {

static std::atomic<bool> PreventStarvation = {false};

void BackgroundQueue::preventThreadStarvationInTests() {
  PreventStarvation.store(true);
}

bool BackgroundQueue::memoryAvailable() {
#ifdef _WIN32
  if (!ManageMemory)
    return true;
  MEMORYSTATUSEX M{};
  M.dwLength = sizeof(M);
  if (!GlobalMemoryStatusEx(&M))
    return true;
  auto Free = std::min(M.ullAvailPhys, M.ullAvailPageFile);
  auto Now = std::chrono::steady_clock::now();
  unsigned Previous = MemoryLimit;
  if (Free < (2ULL << 30))
    MemoryLimit = 0;
  else if (Free < (4ULL << 30) || MemoryLimit == 0)
    MemoryLimit = 1;
  if (Free < (6ULL << 30))
    HealthySince = {};
  else if (HealthySince == std::chrono::steady_clock::time_point{})
    HealthySince = Now;
  else if (Now - HealthySince >= std::chrono::seconds(10))
    MemoryLimit = ~0u;
  if (Previous != MemoryLimit)
    log("Background memory budget: {0} MiB, worker cap {1}", Free >> 20,
        MemoryLimit == ~0u ? -1 : int(MemoryLimit));
  return Stat.Active < MemoryLimit;
#else
  return true;
#endif
}

void BackgroundQueue::work(std::function<void()> OnIdle) {
  while (true) {
    std::optional<Task> Task;
    {
      std::unique_lock<std::mutex> Lock(Mu);
      CV.wait(Lock, [&] {
        return ShouldStop || !Queue.empty() || canRunLarge();
      });
      if (ShouldStop) {
        Queue.clear();
        Large.clear();
        CV.notify_all();
        return;
      }
      // No blocking inside the compiler. Timed waits let a paused queue
      // notice memory recovery even when no task completes.
      if (!memoryAvailable()) {
        CV.wait_for(Lock, std::chrono::seconds(1));
        continue;
      }
      ++Stat.Active;
      bool UseLarge = canRunLarge() &&
                      (Queue.empty() || Queue.front() < Large.front());
      auto &Ready = UseLarge ? Large : Queue;
      if (UseLarge)
        ++ActiveLarge;
      std::pop_heap(Ready.begin(), Ready.end());
      Task = std::move(Ready.back());
      Ready.pop_back();
      notifyProgress();
    }

    if (Task->ThreadPri != llvm::ThreadPriority::Default &&
        !PreventStarvation.load())
      llvm::set_thread_priority(Task->ThreadPri);
    Task->Run();
    if (Task->ThreadPri != llvm::ThreadPriority::Default)
      llvm::set_thread_priority(llvm::ThreadPriority::Default);

    {
      std::unique_lock<std::mutex> Lock(Mu);
      ++Stat.Completed;
      if (Task->largeImports())
        --ActiveLarge;
      if (Stat.Active == 1 && empty()) {
        // We just finished the last item, the queue is going idle.
        assert(ShouldStop || Stat.Completed == Stat.Enqueued);
        Stat.LastIdle = Stat.Completed;
        if (OnIdle) {
          Lock.unlock();
          OnIdle();
          Lock.lock();
        }
      }
      assert(Stat.Active > 0 && "before decrementing");
      --Stat.Active;
      notifyProgress();
    }
    CV.notify_all();
  }
}

void BackgroundQueue::stop() {
  {
    std::lock_guard<std::mutex> QueueLock(Mu);
    ShouldStop = true;
  }
  CV.notify_all();
}

// Tweaks the priority of a newly-enqueued task, or returns false to cancel it.
bool BackgroundQueue::adjust(Task &T) {
  // It is tempting to drop duplicates of queued tasks, and merely deprioritize
  // duplicates of completed tasks (i.e. reindexing on CDB changes). But:
  //  - the background indexer doesn't support reindexing well, e.g. staleness
  //    is checked at *enqueue* time only, and doesn't account for compile flags
  //  - reindexing on compile flags is often a poor use of CPU in practice
  if (T.Key && !SeenKeys.insert(T.Key).second)
    return false;
  T.QueuePri = std::max(T.QueuePri, Boosts.lookup(T.Tag));
  return true;
}

void BackgroundQueue::push(Task T) {
  {
    std::lock_guard<std::mutex> Lock(Mu);
    if (!adjust(T))
      return;
    auto &Heap = T.largeImports() ? Large : Queue;
    Heap.push_back(std::move(T));
    std::push_heap(Heap.begin(), Heap.end());
    ++Stat.Enqueued;
    notifyProgress();
  }
  CV.notify_all();
}

void BackgroundQueue::append(std::vector<Task> Tasks) {
  {
    std::lock_guard<std::mutex> Lock(Mu);
    for (Task &T : Tasks) {
      if (!adjust(T))
        continue;
      (T.largeImports() ? Large : Queue).push_back(std::move(T));
      ++Stat.Enqueued;
    }
    std::make_heap(Queue.begin(), Queue.end());
    std::make_heap(Large.begin(), Large.end());
    notifyProgress();
  }
  CV.notify_all();
}

void BackgroundQueue::boost(llvm::StringRef Tag, unsigned NewPriority) {
  std::lock_guard<std::mutex> Lock(Mu);
  unsigned &Boost = Boosts[Tag];
  bool Increase = NewPriority > Boost;
  Boost = NewPriority;
  if (!Increase)
    return; // existing tasks unaffected

  for (auto *Heap : {&Queue, &Large}) {
    bool Changed = false;
    for (Task &T : *Heap)
      if (Tag == T.Tag && NewPriority > T.QueuePri) {
        T.QueuePri = NewPriority;
        Changed = true;
      }
    if (Changed)
      std::make_heap(Heap->begin(), Heap->end());
  }
  // No need to signal, only rearranged items in the queue.
}

bool BackgroundQueue::blockUntilIdleForTest(
    std::optional<double> TimeoutSeconds) {
  std::unique_lock<std::mutex> Lock(Mu);
  return wait(Lock, CV, timeoutSeconds(TimeoutSeconds),
              [&] { return empty() && Stat.Active == 0; });
}

void BackgroundQueue::notifyProgress() const {
  dlog("Queue: {0}/{1} ({2} active). Last idle at {3}", Stat.Completed,
       Stat.Enqueued, Stat.Active, Stat.LastIdle);
  if (OnProgress)
    OnProgress(Stat);
}

} // namespace clangd
} // namespace clang
