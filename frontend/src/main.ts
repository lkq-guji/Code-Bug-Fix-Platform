import { createApp } from 'vue'
// 公共令牌和组件基线优先加载；页面样式只负责各自的布局。
import './style.css'
import App from './App.vue'

createApp(App).mount('#app')
