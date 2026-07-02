import { AppContent } from "./app/AppContent";
import { GameStateProvider } from "./gameStore";

function App() {
  return (
    <GameStateProvider>
      <AppContent />
    </GameStateProvider>
  );
}

export default App;
