"""
Gemini Video Understanding MCP Server

An MCP server that uses Google's Gemini API to analyze videos and convert them
to text descriptions that Claude Code and other AI agents can understand.

Features:
- Analyze videos up to 6 hours long (Gemini 2.5 Pro)
- Estimate processing time before analysis
- Option to analyze specific time ranges for long videos
- Multiple analysis modes (summary, detailed, transcript, Q&A)
"""

import os
import time
import tempfile
import asyncio
from pathlib import Path
from typing import Optional, Annotated
from datetime import timedelta

from mcp.server.fastmcp import FastMCP
from pydantic import Field

# Initialize the MCP server
mcp = FastMCP("gemini-video-understanding")

# Constants for estimation
TOKENS_PER_FRAME = 66  # Gemini uses ~66 tokens per frame
FRAMES_PER_SECOND = 1  # Gemini samples 1 frame per second
UPLOAD_SPEED_MBPS = 10  # Assume conservative upload speed
PROCESSING_OVERHEAD_SECONDS = 30  # Base processing overhead

# Video duration thresholds (in seconds)
SHORT_VIDEO_THRESHOLD = 300  # 5 minutes
MEDIUM_VIDEO_THRESHOLD = 1800  # 30 minutes
LONG_VIDEO_THRESHOLD = 7200  # 2 hours
MAX_VIDEO_DURATION = 21600  # 6 hours (Gemini 2.5 Pro limit)


def get_gemini_client():
    """Initialize and return the Gemini client."""
    try:
        from google import genai
        api_key = os.environ.get("GEMINI_API_KEY")
        if not api_key:
            raise ValueError("GEMINI_API_KEY environment variable is not set")
        return genai.Client(api_key=api_key)
    except ImportError:
        raise ImportError("Please install google-genai: pip install google-genai")


def estimate_video_duration(file_path: str) -> Optional[float]:
    """Estimate video duration using ffprobe if available, otherwise return None."""
    try:
        import subprocess
        result = subprocess.run(
            [
                "ffprobe", "-v", "error", "-show_entries",
                "format=duration", "-of", "default=noprint_wrappers=1:nokey=1",
                file_path
            ],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode == 0:
            return float(result.stdout.strip())
    except Exception:
        pass
    return None


def get_file_size_mb(file_path: str) -> float:
    """Get file size in megabytes."""
    return os.path.getsize(file_path) / (1024 * 1024)


def format_duration(seconds: float) -> str:
    """Format duration in human-readable format."""
    td = timedelta(seconds=int(seconds))
    hours, remainder = divmod(td.seconds, 3600)
    minutes, secs = divmod(remainder, 60)

    if td.days > 0:
        return f"{td.days}d {hours}h {minutes}m"
    elif hours > 0:
        return f"{hours}h {minutes}m {secs}s"
    elif minutes > 0:
        return f"{minutes}m {secs}s"
    else:
        return f"{secs}s"


def calculate_estimates(file_path: str, duration_seconds: Optional[float] = None) -> dict:
    """Calculate time and token estimates for video analysis."""
    file_size_mb = get_file_size_mb(file_path)

    # Get or estimate duration
    if duration_seconds is None:
        duration_seconds = estimate_video_duration(file_path)

    if duration_seconds is None:
        # Rough estimate: assume 1 minute of video per 10MB for MP4
        duration_seconds = (file_size_mb / 10) * 60
        duration_estimated = True
    else:
        duration_estimated = False

    # Calculate estimates
    upload_time = (file_size_mb * 8) / UPLOAD_SPEED_MBPS  # seconds

    # Token estimation
    total_frames = duration_seconds * FRAMES_PER_SECOND
    video_tokens = int(total_frames * TOKENS_PER_FRAME)

    # Processing time estimation (roughly 1 second per 10 seconds of video + overhead)
    processing_time = (duration_seconds / 10) + PROCESSING_OVERHEAD_SECONDS

    total_estimated_time = upload_time + processing_time

    # Determine video category
    if duration_seconds <= SHORT_VIDEO_THRESHOLD:
        category = "short"
        recommendation = "Full analysis recommended"
    elif duration_seconds <= MEDIUM_VIDEO_THRESHOLD:
        category = "medium"
        recommendation = "Full analysis possible, segment analysis available for faster results"
    elif duration_seconds <= LONG_VIDEO_THRESHOLD:
        category = "long"
        recommendation = "Consider analyzing specific time segments for faster results"
    elif duration_seconds <= MAX_VIDEO_DURATION:
        category = "very_long"
        recommendation = "Strongly recommend analyzing specific time segments"
    else:
        category = "exceeds_limit"
        recommendation = "Video exceeds 6-hour limit. Must use segment analysis."

    return {
        "file_size_mb": round(file_size_mb, 2),
        "duration_seconds": round(duration_seconds, 1),
        "duration_formatted": format_duration(duration_seconds),
        "duration_estimated": duration_estimated,
        "estimated_upload_time": format_duration(upload_time),
        "estimated_processing_time": format_duration(processing_time),
        "total_estimated_time": format_duration(total_estimated_time),
        "estimated_tokens": video_tokens,
        "video_category": category,
        "recommendation": recommendation,
        "exceeds_limit": duration_seconds > MAX_VIDEO_DURATION
    }


@mcp.tool()
def estimate_video_analysis(
    video_path: Annotated[str, Field(description="Path to the video file to analyze")],
    known_duration_seconds: Annotated[Optional[float], Field(description="If you know the video duration in seconds, provide it here for more accurate estimates")] = None
) -> dict:
    """
    Estimate processing time and resources needed before analyzing a video.

    Returns estimates for upload time, processing time, token usage, and
    recommendations for whether to use full or segment analysis.

    ALWAYS call this before analyze_video for videos you haven't processed before.
    """
    if not os.path.exists(video_path):
        return {"error": f"Video file not found: {video_path}"}

    estimates = calculate_estimates(video_path, known_duration_seconds)

    # Build response message
    response = {
        "status": "estimate_complete",
        "file": os.path.basename(video_path),
        **estimates,
        "proceed_options": []
    }

    if estimates["exceeds_limit"]:
        response["proceed_options"] = [
            "Use analyze_video_segment to analyze specific time ranges",
            "Split video into smaller parts externally"
        ]
    elif estimates["video_category"] in ["long", "very_long"]:
        response["proceed_options"] = [
            f"Proceed with full analysis (estimated: {estimates['total_estimated_time']})",
            "Use analyze_video_segment for specific time ranges (faster)",
            "Ask user if they want to analyze specific sections"
        ]
        response["user_prompt"] = (
            f"This video is {estimates['duration_formatted']} long. "
            f"Full analysis will take approximately {estimates['total_estimated_time']}. "
            "Would you like to:\n"
            "1. Analyze the entire video\n"
            "2. Analyze specific time ranges (e.g., first 10 minutes, 1:30:00-1:45:00)\n"
            "3. Get a quick summary of key moments only"
        )
    else:
        response["proceed_options"] = [
            f"Proceed with full analysis (estimated: {estimates['total_estimated_time']})"
        ]

    return response


@mcp.tool()
async def analyze_video(
    video_path: Annotated[str, Field(description="Path to the video file to analyze")],
    mode: Annotated[str, Field(description="Analysis mode: 'summary' (quick overview), 'detailed' (comprehensive analysis), 'transcript' (extract speech), 'timeline' (timestamped events)")] = "summary",
    custom_prompt: Annotated[Optional[str], Field(description="Custom prompt for analysis. If provided, overrides the mode.")] = None,
    confirm_long_video: Annotated[bool, Field(description="Set to True to confirm processing of videos over 30 minutes")] = False
) -> dict:
    """
    Analyze a video file using Gemini AI.

    For videos over 30 minutes, set confirm_long_video=True or use analyze_video_segment instead.

    Modes:
    - summary: Quick 2-3 paragraph overview
    - detailed: Comprehensive scene-by-scene analysis
    - transcript: Extract and transcribe spoken content
    - timeline: Timestamped list of key events and scenes
    """
    if not os.path.exists(video_path):
        return {"error": f"Video file not found: {video_path}"}

    # Check duration and warn for long videos
    estimates = calculate_estimates(video_path)

    if estimates["exceeds_limit"]:
        return {
            "error": "Video exceeds 6-hour limit",
            "duration": estimates["duration_formatted"],
            "suggestion": "Use analyze_video_segment to analyze specific time ranges"
        }

    if estimates["video_category"] in ["long", "very_long"] and not confirm_long_video:
        return {
            "status": "confirmation_required",
            "message": f"This video is {estimates['duration_formatted']} long.",
            "estimated_time": estimates["total_estimated_time"],
            "action_required": "Set confirm_long_video=True to proceed, or use analyze_video_segment for specific time ranges",
            "estimates": estimates
        }

    # Build the prompt based on mode
    prompts = {
        "summary": """Provide a concise summary of this video in 2-3 paragraphs.
            Include: main topic/theme, key points or events, and overall takeaway.""",

        "detailed": """Provide a comprehensive analysis of this video including:
            1. Overview and main theme
            2. Detailed scene-by-scene breakdown
            3. Key visual elements and their significance
            4. Audio/speech content summary
            5. Notable moments or highlights
            6. Overall assessment and key takeaways""",

        "transcript": """Extract and transcribe all spoken content from this video.
            Format as a transcript with speaker identification where possible.
            Include timestamps for major sections or speaker changes.""",

        "timeline": """Create a timestamped timeline of this video including:
            - [MM:SS] Event/scene description
            List all significant events, scene changes, and key moments.
            Be thorough but concise in descriptions."""
    }

    prompt = custom_prompt if custom_prompt else prompts.get(mode, prompts["summary"])

    try:
        client = get_gemini_client()

        # Upload the video
        print(f"Uploading video: {video_path}")
        video_file = client.files.upload(file=video_path)
        print(f"Upload complete: {video_file.uri}")

        # Wait for processing
        print("Waiting for video processing...")
        while video_file.state.name == "PROCESSING":
            await asyncio.sleep(2)
            video_file = client.files.get(name=video_file.name)

        if video_file.state.name == "FAILED":
            return {"error": f"Video processing failed: {video_file.state.name}"}

        print("Generating analysis...")
        response = client.models.generate_content(
            model="gemini-3-flash-preview",
            contents=[video_file, prompt]
        )

        return {
            "status": "success",
            "file": os.path.basename(video_path),
            "mode": mode if not custom_prompt else "custom",
            "duration": estimates["duration_formatted"],
            "analysis": response.text
        }

    except Exception as e:
        return {"error": str(e)}


@mcp.tool()
async def analyze_video_segment(
    video_path: Annotated[str, Field(description="Path to the video file")],
    start_time: Annotated[str, Field(description="Start time in format 'HH:MM:SS' or 'MM:SS' or seconds (e.g., '1:30:00', '5:30', '90')")],
    end_time: Annotated[str, Field(description="End time in format 'HH:MM:SS' or 'MM:SS' or seconds")],
    prompt: Annotated[str, Field(description="What to analyze in this segment")] = "Analyze this video segment in detail. Describe what happens, any speech or text, and key visual elements."
) -> dict:
    """
    Analyze a specific time segment of a video.

    Useful for:
    - Long videos where full analysis would take too long
    - Focusing on specific scenes or moments
    - Extracting information from known timestamps

    Time formats accepted: 'HH:MM:SS', 'MM:SS', or total seconds
    """
    if not os.path.exists(video_path):
        return {"error": f"Video file not found: {video_path}"}

    def parse_time(time_str: str) -> float:
        """Parse time string to seconds."""
        time_str = time_str.strip()

        # Try parsing as pure seconds
        try:
            return float(time_str)
        except ValueError:
            pass

        # Parse HH:MM:SS or MM:SS
        parts = time_str.split(":")
        if len(parts) == 3:
            h, m, s = parts
            return int(h) * 3600 + int(m) * 60 + float(s)
        elif len(parts) == 2:
            m, s = parts
            return int(m) * 60 + float(s)
        else:
            raise ValueError(f"Invalid time format: {time_str}")

    try:
        start_seconds = parse_time(start_time)
        end_seconds = parse_time(end_time)

        if end_seconds <= start_seconds:
            return {"error": "End time must be after start time"}

        segment_duration = end_seconds - start_seconds

        # Extract segment using ffmpeg
        try:
            import subprocess

            with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tmp:
                tmp_path = tmp.name

            cmd = [
                "ffmpeg", "-y", "-i", video_path,
                "-ss", str(start_seconds),
                "-t", str(segment_duration),
                "-c", "copy",
                tmp_path
            ]

            result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

            if result.returncode != 0:
                # Try with re-encoding if copy fails
                cmd = [
                    "ffmpeg", "-y", "-i", video_path,
                    "-ss", str(start_seconds),
                    "-t", str(segment_duration),
                    "-c:v", "libx264", "-c:a", "aac",
                    tmp_path
                ]
                subprocess.run(cmd, capture_output=True, timeout=600)

        except FileNotFoundError:
            return {
                "error": "ffmpeg not found. Please install ffmpeg to use segment analysis.",
                "suggestion": "Install ffmpeg: brew install ffmpeg (macOS) or apt install ffmpeg (Linux)"
            }

        # Analyze the extracted segment
        client = get_gemini_client()

        video_file = client.files.upload(file=tmp_path)

        while video_file.state.name == "PROCESSING":
            await asyncio.sleep(1)
            video_file = client.files.get(name=video_file.name)

        if video_file.state.name == "FAILED":
            os.unlink(tmp_path)
            return {"error": "Video segment processing failed"}

        response = client.models.generate_content(
            model="gemini-3-flash-preview",
            contents=[video_file, prompt]
        )

        # Clean up
        os.unlink(tmp_path)

        return {
            "status": "success",
            "file": os.path.basename(video_path),
            "segment": f"{start_time} - {end_time}",
            "segment_duration": format_duration(segment_duration),
            "analysis": response.text
        }

    except Exception as e:
        return {"error": str(e)}


@mcp.tool()
async def ask_video_question(
    video_path: Annotated[str, Field(description="Path to the video file")],
    question: Annotated[str, Field(description="Question to ask about the video")],
    provide_timestamps: Annotated[bool, Field(description="Include timestamps in the answer when relevant")] = True
) -> dict:
    """
    Ask a specific question about a video's content.

    Examples:
    - "What color shirt is the speaker wearing?"
    - "What products are shown in this video?"
    - "Summarize the main argument being made"
    - "At what timestamp does the demo begin?"
    """
    if not os.path.exists(video_path):
        return {"error": f"Video file not found: {video_path}"}

    timestamp_instruction = ""
    if provide_timestamps:
        timestamp_instruction = " Include relevant timestamps in your answer when applicable."

    full_prompt = f"""Question about this video: {question}

Please provide a clear, direct answer.{timestamp_instruction}

If the question cannot be answered based on the video content, explain why."""

    try:
        client = get_gemini_client()

        video_file = client.files.upload(file=video_path)

        while video_file.state.name == "PROCESSING":
            await asyncio.sleep(1)
            video_file = client.files.get(name=video_file.name)

        if video_file.state.name == "FAILED":
            return {"error": "Video processing failed"}

        response = client.models.generate_content(
            model="gemini-3-flash-preview",
            contents=[video_file, full_prompt]
        )

        return {
            "status": "success",
            "file": os.path.basename(video_path),
            "question": question,
            "answer": response.text
        }

    except Exception as e:
        return {"error": str(e)}


@mcp.tool()
def list_supported_formats() -> dict:
    """List video formats supported by Gemini for analysis."""
    return {
        "supported_formats": [
            {"extension": ".mp4", "mime_type": "video/mp4", "notes": "Recommended format"},
            {"extension": ".mpeg", "mime_type": "video/mpeg", "notes": "Supported"},
            {"extension": ".mov", "mime_type": "video/quicktime", "notes": "Supported"},
            {"extension": ".avi", "mime_type": "video/x-msvideo", "notes": "Supported"},
            {"extension": ".flv", "mime_type": "video/x-flv", "notes": "Supported"},
            {"extension": ".mpg", "mime_type": "video/mpg", "notes": "Supported"},
            {"extension": ".webm", "mime_type": "video/webm", "notes": "Supported"},
            {"extension": ".wmv", "mime_type": "video/wmv", "notes": "Supported"},
            {"extension": ".3gp", "mime_type": "video/3gpp", "notes": "Supported"},
        ],
        "max_duration": "6 hours (with Gemini 2.5 Pro)",
        "max_file_size": "2GB per file",
        "notes": [
            "Videos are sampled at 1 frame per second",
            "Audio is also analyzed for speech and sounds",
            "For best results, ensure good video quality"
        ]
    }


# Resource for server info
@mcp.resource("resource://server-info")
def get_server_info() -> dict:
    """Get information about this MCP server's capabilities."""
    return {
        "name": "Gemini Video Understanding",
        "version": "2.0.0",
        "model": "gemini-3-flash-preview",
        "description": "Analyze videos using Google's Gemini 3 Flash AI",
        "capabilities": [
            "Video summarization",
            "Detailed scene analysis",
            "Speech transcription",
            "Timeline generation",
            "Question answering about video content",
            "Segment-specific analysis"
        ],
        "limits": {
            "max_video_duration": "6 hours",
            "max_file_size": "2GB"
        },
        "requirements": {
            "GEMINI_API_KEY": "Required - Get from https://aistudio.google.com/apikey",
            "ffmpeg": "Optional - Required for segment analysis"
        }
    }


if __name__ == "__main__":
    mcp.run(transport="stdio")
