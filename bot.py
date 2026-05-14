import os
import logging
from telegram import Update
from telegram.ext import Application, MessageHandler, CommandHandler, filters, ContextTypes

from definable.agent import Agent
from definable.memory import Memory, SQLiteStore
from definable.tool.decorator import tool
from definable.model.google import Gemini
# from definable.model.openai import OpenAIChat
# from definable.model.deepseek import DeepSeekChat

import gspread
from google.oauth2.service_account import Credentials
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO)

# ── Google Sheets setup ──────────────────────────────────────────
SCOPES = ["https://www.googleapis.com/auth/spreadsheets"]
creds = Credentials.from_service_account_file("service_account.json", scopes=SCOPES)
gc = gspread.authorize(creds)
sheet = gc.open_by_key(os.getenv("GOOGLE_SHEET_ID")).sheet1

# Make sure your sheet has these headers in row 1:
# Timestamp | Customer Name | Phone/Chat ID | Origin | Destination | 
# Container Type | Quantity | Required Date | Raw Conversation | Status

# ── Booking tool (called by agent when all fields are ready) ─────
@tool
def save_booking(
    customer_name: str,
    origin_port: str,
    destination_port: str,
    container_type: str,
    quantity: int,
    required_date: str
) -> str:
    """
    Save a confirmed container booking to the tracking sheet.
    Only call this when ALL fields have been collected and confirmed by the customer.
    """
    from datetime import datetime
    row = [
        datetime.now().strftime("%Y-%m-%d %H:%M"),
        customer_name,
        "",               # phone/chat ID added separately
        origin_port,
        destination_port,
        container_type,
        quantity,
        required_date
    ]
    sheet.append_row(row)
    return (
        f"Booking saved successfully!\n\n"
        f"Summary:\n"
        f"• Customer: {customer_name}\n"
        f"• Route: {origin_port} → {destination_port}\n"
        f"• Container: {quantity}x {container_type}\n"
        f"• Date: {required_date}\n\n"
        f"Our team will confirm within 2 business hours."
    )

# ── Definable agent ──────────────────────────────────────────────
agent = Agent(
    model=Gemini("gemini-3.1-flash-lite-preview"),          # free on Definable starter tier
    # model=OpenAIChat(
    #     id="llama-3.3-70b-versatile",
    #     base_url="https://api.groq.com/openai/v1",
    #     api_key=os.getenv("GROQ_API_KEY")
    #     ),          # free on Definable starter tier
    tools=[save_booking],
    instructions="""You are a friendly booking assistant for MCLPL 
    (Muskan Container Lines Pvt. Ltd.).

    Your job is to collect container booking details from customers 
    one question at a time — never ask multiple questions together.

    Required fields to collect:
    1. Customer name and company
    2. Origin port (e.g. Nhava Sheva, Mundra, Chennai)
    3. Destination port
    4. Container type: 10ft, 20ft, 40ft, or 40ft High Cube
    5. Number of containers
    6. Required loading date

    Once all 6 fields are confirmed, call save_booking immediately.
    
    Be concise. Accept answers in Hindi or English.
    If the customer says something unclear, ask to clarify politely.
    Start by greeting the customer and asking for their name.""",
    memory=Memory(store=SQLiteStore("./conversations.db")),
)

# In-memory store for conversation history per user
conversation_histories = {}

# ── Telegram handlers ────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Reset conversation and start fresh."""
    user_id = str(update.effective_user.id)
    conversation_histories[user_id] = []
    await update.message.reply_text(
        "Welcome to MCLPL Container Booking! 🚢\n"
        "I'll help you book containers quickly.\n\n"
        "Type anything to get started."
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    user_message = update.message.text
    
    # Get or init conversation history for this user
    messages = conversation_histories.get(user_id, [])
    
    # Show typing indicator
    await context.bot.send_chat_action(
        chat_id=update.effective_chat.id, 
        action="typing"
    )
    
    try:
        output = agent.run(
            user_message,
            messages=messages,
            user_id=user_id,
            session_id=user_id
        )
        
        # Store updated history for next turn
        conversation_histories[user_id] = output.messages
        
        await update.message.reply_text(output.content)
        
    except Exception as e:
        logging.error(f"Agent error for user {user_id}: {e}")
        await update.message.reply_text(
            "Sorry, something went wrong. Please try again or "
            "call us directly at [MCLPL number]."
        )

# ── Main ─────────────────────────────────────────────────────────
def main():
    app = Application.builder().token(
        os.getenv("TELEGRAM_BOT_TOKEN")
    ).build()
    
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    
    print("MCLPL Bot is running...")
    app.run_polling()

if __name__ == "__main__":
    main()