import { createApp } from 'vue'
import App from './App.vue'
import './style.css'

// 页面入口只负责挂载，接口读取逻辑由联调工作台统一调度。
createApp(App).mount('#app')
