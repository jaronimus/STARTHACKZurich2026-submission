<!-- Opening slide: "Luck roulette v1.html", unchanged, in a frame. It plays by itself, over and over, while
     the slide is shown and takes no clicks, so the keyboard and presenter remote stay with the slides. -->
<script setup>
import { ref } from 'vue'
import { onSlideEnter, onSlideLeave } from '@slidev/client'
import page from '../Luck roulette v1.html?raw'

const frame = ref(null)
const run = ref(0)      // a new number gives a fresh game
let active = false

function play() {
  const win = frame.value?.contentWindow
  const button = win?.document.getElementById('auto')
  if (!active || !button) return
  // About twice as fast (a full game in about 15 s)
  const later = win.setTimeout.bind(win)
  win.setTimeout = (fn, ms) => later(fn, ms * 0.5)
  const style = win.document.createElement('style')
  // Spin faster, and shrink it a little so wheel and ticket fit on one slide (the buttons take no clicks here)
  style.textContent = '#wheel{transition-duration:1.5s!important}.wrap{width:380px!important}.btns{display:none!important}'
    + '.mq{padding-top:10px!important;padding-bottom:10px!important}.tbl{padding-top:14px!important;padding-bottom:0!important}'
  win.document.head.append(style)
  const el = id => win.document.getElementById(id)
  // When a game is over, leave the verdict up for a moment, then start a new one, as long as the slide is shown
  const loop = () => {
    if (!active) return
    if (el('spin').textContent !== 'Game over' || button.disabled) return later(loop, 500)
    later(() => {
      if (!active) return
      el('again').click()
      later(() => button.click(), 700)
      later(loop, 1500)
    }, 4000)
  }
  later(() => { button.click(); loop() }, 700)
}

onSlideEnter(() => { active = true; run.value++ })
onSlideLeave(() => { active = false })
</script>

<template>
  <div class="roulette">
    <iframe :key="run" ref="frame" :srcdoc="page" title="Roulette parody" tabindex="-1" @load="play" />
  </div>
</template>

<style scoped>
.roulette { position: absolute; inset: 0; overflow: hidden; background: #084a2f; }
/* The page is laid out for 1280 x 720, the slide is 980 x 551 */
iframe { width: 1280px; height: 720px; border: 0; transform: scale(0.765625); transform-origin: top left; pointer-events: none; }
</style>
