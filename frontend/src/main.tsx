import React from 'react';
import ReactDOM from 'react-dom/client';
import { ConfigProvider, theme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import App from './App';
import './styles.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ConfigProvider locale={zhCN} theme={{
      algorithm: theme.darkAlgorithm,
      token: {
        colorPrimary: '#52ebd5',
        colorInfo: '#61c8f2',
        colorSuccess: '#59e2b2',
        colorBgBase: '#081521',
        colorBgContainer: '#0d2030',
        colorBgElevated: '#102535',
        colorText: '#edf6ff',
        colorTextSecondary: '#a6bbcc',
        colorBorder: '#315161',
        colorBorderSecondary: '#213b4c',
        borderRadius: 9,
        fontFamily: 'Inter, "Segoe UI", "Microsoft YaHei", sans-serif',
      },
      components: {
        Button: {primaryColor: '#052326'},
        Card: {headerBg: '#102535'},
        Table: {headerBg: '#112838'},
      },
    }}>
      <App/>
    </ConfigProvider>
  </React.StrictMode>,
);
