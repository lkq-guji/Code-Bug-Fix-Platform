import { createApp } from 'vue'
import App from './App.vue'
import './style.css'

// 页面入口只负责挂载，工作台和联调页由根组件切换。
createApp(App).mount('#app')
