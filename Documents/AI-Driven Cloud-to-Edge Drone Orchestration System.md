# Project Document: AI-Driven Cloud-to-Edge Drone Orchestration System

### 1. The Core Project Idea

The objective of this project is to build a professional-grade, distributed cyber-physical system that bridges natural language processing with physical robotics.

Instead of writing rigid, hardcoded flight scripts, the system allows a user to input a free-flowing text command (e.g., "Take off, fly to the large tree at these coordinates, and measure its height"). An AI orchestrator in the cloud backend parses this intent, translates it into a standardized aerospace mission, and dispatches it to a drone.

Crucially, the system mirrors enterprise drone architecture by employing **Dual-Core Task Segregation**. The drone's "Flight Controller" purely handles stabilization and GPS routing, while a secondary "Companion Computer" executes the dynamically assigned AI vision tasks (like measuring the tree) via a middleware layer. While the drone flies its mission, it streams low-latency telemetry (altitude, battery) and live video back to the user's dashboard. For development, the physical drone is entirely replaced by a mathematically accurate 3D physics simulator, allowing rapid, cost-free iteration.

### 2. The Chosen Tech Stack & Justifications

The stack is selected to maximize performance on your specific hardware (M3 Mac, 16GB RAM) while strictly utilizing industry-standard robotics tools.

- **Development AI Agent:** Ollama + Qwen2.5-Coder 7B + Cline + Tavily MCP.
    
    - _Why:_ Your M3 Mac with 16GB of unified memory cannot comfortably run heavy models while also running 3D physics simulators. The Qwen2.5-Coder 7B model is highly capable but only consumes ~4.5 GB of RAM. By pairing it with the Cline VS Code extension and Tavily's web search MCP (configured in your `cline_mcp_settings.json`), you get a free, autonomous coding agent that can read live documentation.
        
- **Operating System & Middleware:** Ubuntu 22.04 & ROS 2 Humble.
    
    - _Why:_ ROS 2 (Robot Operating System) is the global standard for robotics edge-computing. It uses a decentralized DDS (Data Distribution Service) to pass data seamlessly between the camera, the AI script, and the network interface.
        
- **Simulation & Flight Stack:** PX4 SITL & Gazebo.
    
    - _Why:_ PX4 is the industry-leading open-source flight control software, and Gazebo is a high-fidelity 3D robotics simulator. Using Software-In-The-Loop (SITL) means the exact code you write for this simulation can be copy-pasted onto a real drone later.
        
- **Cloud-to-Drone Bridge:** MAVSDK & Micro-XRCE-DDS.
    
    - _Why:_ MAVSDK allows your web backend to talk to the drone using MAVLink, the standard aerospace communication protocol. Micro-XRCE-DDS acts as the internal bridge between the drone's flight controller and the ROS 2 companion computer.
        
- **Real-Time Networking:** WebSockets & WebRTC.
    
    - _Why:_ WebSockets keep a permanent pipe open for high-frequency data (like battery and GPS telemetry), while WebRTC is mandatory for sub-second, ultra-low latency video streaming from the drone's camera to the browser.
        

### 3. High-Level Development Flow

1. **Phase 1: Environment & AI Setup.** Configure the local AI coding assistant to help write the ROS 2 and Node.js code.
    
2. **Phase 2: The Virtual World.** Install the Gazebo simulator and PX4 flight stack so you have a virtual drone that responds to commands.
    
3. **Phase 3: The Brain (Backend).** Build a Node.js server that uses LLM Function Calling to translate human text into MAVSDK flight commands.
    
4. **Phase 4: The Edge (Companion Computer).** Write ROS 2 nodes to ingest the simulated camera feed, run the "tree measurement" logic, and format the output.
    
5. **Phase 5: The Interface (Frontend).** Build the web dashboard to accept user text and display the incoming WebRTC video and WebSocket telemetry.
    

### 4. Detailed Step-by-Step Development Flow

#### Step 1: Initializing the Development Environment

- **Action:** Boot up your Ubuntu 22.04 environment (either via a Virtual Machine, native installation, or remote server, since M3 Macs run ARM architecture and ROS 2/Gazebo heavily rely on x86/Linux compatibility, though ARM builds exist, Ubuntu is safest).
    
- **Action:** In VS Code on your Mac, ensure Ollama is running `qwen2.5-coder:7b`.
    
- **Action:** Verify Cline is configured properly by ensuring `cline_mcp_settings.json` correctly points to the Tavily MCP server so your AI can help you debug ROS 2 errors.
    

#### Step 2: Standing up the Simulation (PX4 & Gazebo)

- **Action:** Clone the PX4 Autopilot repository and run its setup scripts for Ubuntu.
    
- **Action:** Build the SITL target and launch Gazebo. _Test:_ You should see a 3D world with a quadcopter sitting on the ground.
    
- **Action:** Open a terminal and use the PX4 command line to type `commander takeoff`. The virtual drone should fly up. This confirms your physics engine works.
    

#### Step 3: Integrating the ROS 2 Middleware

- **Action:** Install ROS 2 Humble.
    
- **Action:** Build and run the `Micro-XRCE-DDS` agent. This bridges the PX4 simulator's internal data into ROS 2 topics.
    
- **Action:** Create a ROS 2 workspace (`~/ros2_ws`). Use Cline to help you write a basic ROS 2 Python node that subscribes to the `/fmu/out/vehicle_odometry` topic. _Test:_ Your terminal should print the drone's live X/Y/Z coordinates as it flies in Gazebo.
    

#### Step 4: Building the AI Dispatcher (Backend)

- **Action:** Initialize a Node.js project. Install the `mavsdk` npm package.
    
- **Action:** Integrate an LLM API (like Groq or Gemini's free tier). Define "Function Calling" schemas so the LLM knows it has a tool called `dispatch_drone(latitude, longitude, task)`.
    
- **Action:** Write the backend logic: When the LLM outputs a `dispatch_drone` command, the backend uses MAVSDK to connect to the PX4 simulator via UDP, upload the waypoints, and arm the drone.
    

#### Step 5: Handling the Edge Payload (Camera & Vision)

- **Action:** In Gazebo, spawn a drone model that includes a simulated camera.
    
- **Action:** Use the `ros_gz_bridge` to pipe the video frames from Gazebo's virtual world into your ROS 2 workspace.
    
- **Action:** Write a ROS 2 node (representing your "Companion Computer" logic) that captures these image frames, runs a basic OpenCV script (e.g., drawing a bounding box to "measure" an object), and publishes the processed image.
    

#### Step 6: Telemetry and Video Networking (Frontend Integration)

- **Action:** Create a React frontend with a text input box, a video player, and a telemetry dashboard.
    
- **Action:** On your Node.js backend, set up a WebSocket server. Route the ROS 2 odometry data (altitude, speed) through the WebSocket to the React frontend.
    
- **Action:** Set up a WebRTC pipeline (using a library like `node-webrtc` or `mediasoup`). Route the processed video frames from your ROS 2 node through the WebRTC connection directly to the browser.
    
- **Action:** Run the full end-to-end test: Type a command, watch the backend LLM parse it, watch the drone take off in Gazebo, and see the live video and data appear on your React dashboard.