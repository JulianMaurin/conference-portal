(function () {
  'use strict';

  // A live Vimeo player counts back from its live edge, so the talk start is a moving position:
  // "0:45 into the stream" is "-12:15" once the stream has run 13 minutes. The player reports a
  // duration of 0 when live (which also catches a talk whose own link is a live event the server
  // cannot recognize). Then the button hides (the player refuses every seek while live) and the
  // hint shows the position to drag to, updated every second. For a recording the button jumps,
  // and the hint appears if the player refuses.
  function formatBack(seconds) {
    var total = Math.max(0, Math.round(seconds));
    var hours = Math.floor(total / 3600);
    var minutes = Math.floor((total % 3600) / 60);
    var secs = String(total % 60).padStart(2, '0');
    var head = hours ? hours + ':' + String(minutes).padStart(2, '0') : String(minutes);
    return '-' + head + ':' + secs;
  }

  function initVimeoPlayer() {
    var iframe = document.querySelector('#video-iframe[data-video-provider="vimeo"]');
    var hint = document.getElementById('jump-to-time-hint');
    if (!iframe || !hint || !globalThis.Vimeo || !globalThis.Vimeo.Player) {
      return;
    }
    var button = document.getElementById('jump-to-time');
    var offset = Number(hint.dataset.offset);
    var player = new globalThis.Vimeo.Player(iframe);

    function showHint() {
      hint.hidden = false;
    }

    var liveTimer = null;

    function showLivePosition() {
      if (!document.body.contains(iframe)) {
        if (liveTimer !== null) {
          clearInterval(liveTimer);
          liveTimer = null;
        }
        return;
      }
      player
        .getSeekable()
        .then(function (ranges) {
          if (!ranges.length) {
            return;
          }
          // Each range is a [start, end] pair; the last end is the live edge.
          var liveEdge = ranges[ranges.length - 1][1];
          if (liveEdge <= offset) {
            // The live stream has not reached this talk's offset yet; keep the initial hint.
            return;
          }
          var position = formatBack(liveEdge - offset);
          hint.textContent = hint.dataset.liveTemplate.replace('__POS__', position);
        })
        .catch(function () {
          // The player is gone or not ready yet; the next tick tries again.
        });
    }

    player
      .getDuration()
      .then(function (duration) {
        if (duration !== 0) {
          return;
        }
        if (button) {
          button.hidden = true;
          if (button.nextElementSibling) {
            button.nextElementSibling.hidden = true;
          }
        }
        showHint();
        showLivePosition();
        liveTimer = setInterval(showLivePosition, 1000);
      })
      .catch(function () {
        // Without a duration the page cannot tell live from recorded, so it leaves the button.
      });

    if (!button) {
      return;
    }

    button.addEventListener('click', function () {
      player.setCurrentTime(Number(button.dataset.offset)).catch(showHint);
    });
  }

  // The YouTube IFrame API calls onYouTubeIframeAPIReady once YT.Player exists. This script loads
  // before youtube.com/iframe_api so the callback is registered in time.
  globalThis.onYouTubeIframeAPIReady = function () {
    var iframe = document.querySelector('#video-iframe[data-video-provider="youtube"]');
    if (!iframe || !globalThis.YT || !globalThis.YT.Player) {
      return;
    }
    var player = new globalThis.YT.Player(iframe.id, {
      events: {
        onReady: function () {
          var jumpButton = document.getElementById('jump-to-time');
          if (!jumpButton || !jumpButton.dataset.offset) {
            return;
          }
          var startTime = Number(jumpButton.dataset.offset);
          jumpButton.addEventListener('click', function () {
            player.seekTo(startTime, true);
          });
        },
      },
    });
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initVimeoPlayer);
  } else {
    initVimeoPlayer();
  }
})();
