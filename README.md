# AI Fusion Assistant

An intelligent AI-powered assistant for Autodesk Fusion 360 that helps you create 3D models using natural language commands.

## 🌟 Features

- **Natural Language Processing**: Create 3D models by describing what you want in plain English
- **Comprehensive Fusion 360 Integration**: Supports sketches, extrusions, revolves, fillets, chamfers, patterns, and more
- **AI Image-to-3D Conversion**: Convert images to 3D models
- **Smart Body Management**: Automatic alignment, centering, and organization
- **Advanced Features**: Mirror, scale, combine, intersect, and cut operations
- **Chat History**: Maintains context for seamless conversations

## 📋 Prerequisites

- **Autodesk Fusion 360** (latest version recommended)
- **Python 3.7+** (bundled with Fusion 360)
- **OpenAI API Key** (for AI functionality)

## 🚀 Installation

### First-Time Setup

1. **Clone this repository**
   ```bash
   git clone https://github.com/YOUR_USERNAME/AI_Fusion_Assistant.git
   ```

2. **Set up your OpenAI API Key**
   
   **Option A: Environment Variable (Recommended)**
   ```bash
   # Windows (PowerShell)
   [System.Environment]::SetEnvironmentVariable('OPENAI_API_KEY', 'your-api-key-here', 'User')
   
   # Windows (Command Prompt)
   setx OPENAI_API_KEY "your-api-key-here"
   ```
   
   **Option B: Edit config.py**
   - Open `config.py`
   - Replace the API key value (but **DO NOT commit this change**)

3. **Install the Add-in in Fusion 360**
   - Open Fusion 360
   - Go to **Tools** → **Add-Ins** → **Scripts and Add-Ins**
   - Click the **Add-Ins** tab
   - Click the green **+** button next to "My Add-Ins"
   - Navigate to the cloned `AI_Fusion_Assistant` folder
   - Select the folder and click **OK**
   - Select "AI_Fusion_Assistant" from the list
   - Click **Run** to start the add-in

### Installing on Additional Laptops

1. **Clone the repository** (same as step 1 above)
2. **Set up your API key** (same as step 2 above)
3. **Install in Fusion 360** (same as step 3 above)

That's it! Your AI Assistant will be available on any laptop where you follow these steps.

## 🔄 Keeping Your Add-in Updated

When you make changes on one laptop and want to sync them to others:

1. **On the laptop where you made changes:**
   ```bash
   cd path/to/AI_Fusion_Assistant
   git add .
   git commit -m "Description of your changes"
   git push
   ```

2. **On other laptops:**
   ```bash
   cd path/to/AI_Fusion_Assistant
   git pull
   ```

3. **Reload the add-in in Fusion 360:**
   - Go to **Tools** → **Add-Ins** → **Scripts and Add-Ins**
   - Select "AI_Fusion_Assistant"
   - Click **Stop** then **Run**

## 💡 Usage

Once installed and running:

1. The AI Assistant palette will appear in Fusion 360
2. Type your commands in natural language, for example:
   - "Create a cube 50mm on each side"
   - "Add a 5mm fillet to all edges"
   - "Create a cylinder 30mm diameter and 100mm tall"
   - "Mirror this body across the XY plane"

## 📁 Project Structure

```
AI_Fusion_Assistant/
├── AI_Fusion_Assistant.py      # Main add-in entry point
├── AI_Fusion_Assistant.manifest # Add-in metadata
├── config.py                    # Configuration settings
├── commands/                    # Command handlers
│   ├── ai_handler.py           # AI processing logic
│   ├── chat_handler.py         # Chat interface
│   └── features/               # Feature implementations
├── lib/                        # External libraries
└── .gitignore                  # Git ignore rules
```

## ⚠️ Important Security Notes

- **Never commit your API key** to GitHub
- The `.gitignore` file is configured to exclude sensitive data
- Use environment variables for API keys when possible
- If you accidentally commit an API key, **revoke it immediately** and generate a new one

## 🐛 Troubleshooting

### Add-in won't start
- Check the Fusion 360 Text Commands window for error messages
- Verify your API key is set correctly
- Ensure all files were cloned properly

### Changes not appearing
- Stop and restart the add-in in Fusion 360
- Check that you pulled the latest changes from GitHub

### API errors
- Verify your OpenAI API key is valid
- Check your internet connection
- Ensure you have API credits available

## 📝 License

This project is for personal use. Modify and distribute as needed.

## 🤝 Contributing

Since this is your personal project, you can:
- Create branches for experimental features
- Use issues to track bugs and ideas
- Tag releases for stable versions

## 📧 Support

For issues or questions, create an issue in the GitHub repository.

---

**Enjoy creating with AI! 🎨🤖**
