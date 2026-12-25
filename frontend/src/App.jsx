
import { useEffect, useState } from "react";
import "./App.css";

const API_URL = import.meta.env.VITE_API_URL;

function formatLabel(value) {
  return value
    .replace(/_/g, " ")
    .replace(/\b\w/g, (letter) => letter.toUpperCase());
}


function ResultView({ data }) {
  if (data === null || data === undefined) return null;

  // Special display for individual menu dishes
  if (
    typeof data === "object" &&
    !Array.isArray(data) &&
    data.id?.startsWith("D") &&
    data.name
  ) {
    return (
      <div className="dish-card">
        <div className="dish-heading">
          <h3>{data.name}</h3>
          <span className={data.veg_type === "veg" ? "veg-label" : "nonveg-label"}>
            {data.veg_type === "veg" ? "VEG" : "NON-VEG"}
          </span>
        </div>

        <h2 className="dish-price">₹{data.price}</h2>

        <div className="dish-info">
          <span>⭐ {data.rating ?? "N/A"}</span>
          <span>🕒 {data.prep_minutes ?? "N/A"} min</span>
        </div>

        <div className="dish-details">
          <p><strong>Dish ID:</strong> {data.id}</p>
          <p><strong>Spice level:</strong> {data.spice_level ?? "N/A"}</p>
          <p><strong>Jain friendly:</strong> {data.jain_friendly ? "Yes" : "No"}</p>
          <p>
            <strong>Allergens:</strong>{" "}
            {Array.isArray(data.allergens) && data.allergens.length
              ? data.allergens.join(", ")
              : "None listed"}
          </p>
        </div>
      </div>
    );
  }

  if (Array.isArray(data)) {
    if (data.length === 0) {
      return <p className="empty-result">No items found.</p>;
    }

    return (
      <div className="result-list">
        {data.map((item, index) => (
          <div className="result-card" key={index}>
            <ResultView data={item} />
          </div>
        ))}
      </div>
    );
  }

  if (typeof data === "object") {
    return (
      <div className="result-fields">
        {Object.entries(data).map(([key, value]) => {
          if (value === null || value === undefined) return null;

          return (
            <div className="result-field" key={key}>
              {Array.isArray(value) || typeof value === "object" ? (
                <>
                  <h4>{formatLabel(key)}</h4>
                  <ResultView data={value} />
                </>
              ) : (
                <p>
                  <strong>{formatLabel(key)}:</strong>{" "}
                  {typeof value === "boolean"
                    ? value ? "Yes" : "No"
                    : String(value)}
                </p>
              )}
            </div>
          );
        })}
      </div>
    );
  }

  return <p>{String(data)}</p>;
}


function App() {
  const [message, setMessage] = useState("");
  const [messages, setMessages] = useState([]);
  const [auth, setAuth] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  // Generate a test authentication token
  useEffect(() => {
    async function generateToken() {
      try {
        const response = await fetch(`${API_URL}/api/eval/token`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            diet: "veg",
            allergens: [],
            city: "Hyderabad",
            budget: 500,
          }),
        });

        if (!response.ok) {
          throw new Error("Token generation failed");
        }

        const data = await response.json();
        setAuth(`Bearer ${data.token}`);
      } catch (err) {
        setError("Unable to connect to the backend.");
      }
    }

    generateToken();
  }, []);

  // Send message to backend agent
  const sendMessage = async () => {
    if (!message.trim() || loading) return;

    if (!auth) {
      setError("Authentication is not ready yet.");
      return;
    }

    const userMessage = message;

    setMessages((previous) => [
      ...previous,
      { text: userMessage, sender: "user" },
    ]);

    setMessage("");
    setLoading(true);
    setError("");

    try {
      const response = await fetch(`${API_URL}/api/agent/chat`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: auth,
        },
        body: JSON.stringify({
          message: userMessage,
        }),
      });

      const data = await response.json();

      if (!response.ok) {
        throw new Error(data.detail || "Request failed");
      }

      setMessages((previous) => [
        ...previous,
        {
          text: data.reply || "Here are your results.",
          sender: "bot",
          result: data.result,
        },
      ]);
    } catch (err) {
      setError(err.message || "Something went wrong.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="app">
      <header className="header">
        <h1>Twiggy Genie</h1>
        <p>Your AI-powered food ordering assistant</p>
      </header>

      <main className="chat-container">
        <div className="welcome">
          <h2>What would you like to eat today?</h2>
          <p>
            Find restaurants, explore menus and manage your orders.
          </p>
          <p className="connection-status">
            <span className={auth ? "status-dot online" : "status-dot"} />
            {auth ? "Connected to Twiggy Genie" : "Connecting..."}
          </p>
        </div>

        <div className="messages">
          {messages.map((item, index) => (
            <div
              className={
                item.sender === "user"
                  ? "user-message"
                  : "bot-message"
              }
              key={index}
            >
              <strong>
                {item.sender === "user" ? "You" : "Twiggy Genie"}
              </strong>

              <p className="message-text">{item.text}</p>

              {item.result !== undefined && item.result !== null && (
                <ResultView data={item.result} />
              )}
            </div>
          ))}

          {loading && (
            <div className="bot-message">
              <strong>Twiggy Genie</strong>
              <p>Twiggy Genie is thinking...</p>
            </div>
          )}
        </div>

        {error && <p className="error">{error}</p>}

        <div className="input-area">
          <input
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            onKeyDown={(e) =>
              e.key === "Enter" && sendMessage()
            }
            placeholder="Find restaurants in Hyderabad..."
            disabled={!auth || loading}
          />

          <button
            onClick={sendMessage}
            disabled={!auth || loading || !message.trim()}
          >
            {loading ? "Sending..." : "Send"}
          </button>
        </div>
      </main>
    </div>
  );
}

export default App;
