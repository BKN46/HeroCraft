import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    host: "0.0.0.0",
    port: 36024,
    strictPort: true,
    allowedHosts: ["toogle.club", ".toogle.club", "localhost", "127.0.0.1"],
    proxy: {
      "/api": {
        target: "http://127.0.0.1:36025",
        changeOrigin: true
      }
    }
  }
});
