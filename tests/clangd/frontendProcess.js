'use strict';

// clang's driver can turn a frontend crash into exit code 1, the same status
// used by an ordinary ill-formed translation unit.
module.exports = function failedProcess(result) {
  return Boolean(result.error || result.signal ||
    (result.status !== 0 && result.status !== 1) ||
    /PLEASE submit a bug report|Stack dump:|frontend command failed due to (signal|exception)|Exception Code: 0x/i
      .test(result.stderr || ''));
};
