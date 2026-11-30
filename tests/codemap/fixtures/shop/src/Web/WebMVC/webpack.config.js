const path = require('path');
const MiniCssExtractPlugin = require('mini-css-extract-plugin');

module.exports = {
    entry: { orders: './src/orders/index.jsx' },
    output: { path: path.resolve(__dirname, 'wwwroot/dist'), filename: '[name].js' },
    module: {
        rules: [
            { test: /\.jsx?$/, exclude: /node_modules/, use: 'babel-loader' },
            { test: /\.less$/, use: [MiniCssExtractPlugin.loader, 'css-loader', 'less-loader'] },
        ],
    },
    plugins: [new MiniCssExtractPlugin({ filename: '[name].css' })],
};
