import React from 'react';
import { createRoot } from 'react-dom/client';
import OrderList from './OrderList';
import './orders.less';

function App() {
    return <OrderList id={1} />;
}

createRoot(document.getElementById('orders-root')).render(<App />);
