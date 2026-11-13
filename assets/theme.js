/*
 * Copyright (c) 2026 Myur Labs UG (haftungsbeschränkt)
 *
 * SPDX-License-Identifier: LicenseRef-MyurLabs-Proprietary
 */

// Theme toggle for Myur Labs. The pre-paint init in <head> sets the initial
// class from localStorage / system preference; this wires up the toggle button.
(function () {
  var KEY = 'myur-theme';

  function isDark() {
    return document.documentElement.classList.contains('dark');
  }

  function setDark(dark) {
    document.documentElement.classList.toggle('dark', dark);
    try { localStorage.setItem(KEY, dark ? 'dark' : 'light'); } catch (e) {}
  }

  function wire() {
    var buttons = document.querySelectorAll('.js-theme-toggle');
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].addEventListener('click', function () { setDark(!isDark()); });
    }
  }

  // Follow the system theme only while the user hasn't made an explicit choice.
  try {
    var mq = window.matchMedia('(prefers-color-scheme: dark)');
    mq.addEventListener('change', function (e) {
      var saved;
      try { saved = localStorage.getItem(KEY); } catch (err) { saved = null; }
      if (!saved) document.documentElement.classList.toggle('dark', e.matches);
    });
  } catch (e) {}

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', wire);
  } else {
    wire();
  }
})();
