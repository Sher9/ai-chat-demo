import React from "react";
import ReactDOM from "react-dom/client";
import { App as AntdApp } from "antd";
import App from "./App.jsx";
import "antd/dist/reset.css";
import "./styles.css";

// 应用入口：把 <App /> 挂载到 index.html 中的 #root 节点。
// 用 antd 的 <App> 包裹，提供 message / Modal 等组件的上下文（主题、挂载容器）。
ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <AntdApp>
      <App />
    </AntdApp>
  </React.StrictMode>
);
