#!/usr/bin/env python3
"""Test script for the Gemini Video MCP Server - Direct API testing."""

import os
import asyncio
import time

# Ensure API key is set via environment variable
if not os.environ.get("GEMINI_API_KEY"):
    print("ERROR: Please set GEMINI_API_KEY environment variable")
    print("Get your free key at: https://aistudio.google.com/apikey")
    exit(1)

# Import the helper functions directly
from server import (
    calculate_estimates,
    get_gemini_client,
    format_duration,
    list_supported_formats
)

VIDEO_PATH = "/Users/adamanz/gemini-video-mcp-server/test_video.mp4"


def test_estimate():
    """Test the estimation function."""
    print("\n" + "="*60)
    print("TEST 1: Estimate Video Analysis")
    print("="*60)

    result = calculate_estimates(VIDEO_PATH)

    print(f"File Size: {result.get('file_size_mb', 'N/A')} MB")
    print(f"Duration: {result.get('duration_formatted', 'N/A')}")
    print(f"Duration Estimated: {result.get('duration_estimated', 'N/A')}")
    print(f"Estimated Upload Time: {result.get('estimated_upload_time', 'N/A')}")
    print(f"Estimated Processing Time: {result.get('estimated_processing_time', 'N/A')}")
    print(f"Total Estimated Time: {result.get('total_estimated_time', 'N/A')}")
    print(f"Estimated Tokens: {result.get('estimated_tokens', 'N/A')}")
    print(f"Video Category: {result.get('video_category', 'N/A')}")
    print(f"Recommendation: {result.get('recommendation', 'N/A')}")

    return result


def test_formats():
    """Test the supported formats function."""
    print("\n" + "="*60)
    print("TEST 2: List Supported Formats")
    print("="*60)

    result = list_supported_formats()

    print("Supported formats:")
    for fmt in result.get("supported_formats", []):
        print(f"  - {fmt['extension']} ({fmt['mime_type']})")

    print(f"\nMax duration: {result.get('max_duration', 'N/A')}")
    print(f"Max file size: {result.get('max_file_size', 'N/A')}")

    return result


async def test_analyze():
    """Test the video analysis with Gemini API."""
    print("\n" + "="*60)
    print("TEST 3: Analyze Video with Gemini API")
    print("="*60)

    try:
        client = get_gemini_client()
        print("Gemini client initialized successfully")

        # Upload the video
        print(f"\nUploading video: {VIDEO_PATH}")
        start_time = time.time()
        video_file = client.files.upload(file=VIDEO_PATH)
        upload_time = time.time() - start_time
        print(f"Upload complete in {upload_time:.1f}s: {video_file.uri}")

        # Wait for processing
        print("Waiting for video processing...")
        while video_file.state.name == "PROCESSING":
            print(".", end="", flush=True)
            await asyncio.sleep(1)
            video_file = client.files.get(name=video_file.name)

        print(f"\nProcessing state: {video_file.state.name}")

        if video_file.state.name == "FAILED":
            print(f"ERROR: Video processing failed")
            return {"error": "Processing failed"}

        # Generate analysis
        print("\nGenerating video summary...")
        prompt = """Provide a concise summary of this video in 2-3 paragraphs.
            Include: main topic/theme, key points or events, and overall takeaway."""

        response = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=[video_file, prompt]
        )

        print("\n" + "-"*40)
        print("VIDEO SUMMARY:")
        print("-"*40)
        print(response.text)

        return {"status": "success", "analysis": response.text}

    except Exception as e:
        print(f"ERROR: {e}")
        return {"error": str(e)}


async def test_question():
    """Test asking a question about the video."""
    print("\n" + "="*60)
    print("TEST 4: Ask Question About Video")
    print("="*60)

    try:
        client = get_gemini_client()

        # Upload the video
        print(f"Uploading video: {VIDEO_PATH}")
        video_file = client.files.upload(file=VIDEO_PATH)

        # Wait for processing
        while video_file.state.name == "PROCESSING":
            await asyncio.sleep(1)
            video_file = client.files.get(name=video_file.name)

        if video_file.state.name == "FAILED":
            print("ERROR: Video processing failed")
            return {"error": "Processing failed"}

        # Ask a question
        question = "What are the main visual elements and colors shown in this video?"
        print(f"Question: {question}\n")

        prompt = f"""Question about this video: {question}

Please provide a clear, direct answer. Include relevant timestamps when applicable.

If the question cannot be answered based on the video content, explain why."""

        response = client.models.generate_content(
            model="gemini-2.0-flash",
            contents=[video_file, prompt]
        )

        print("Answer:")
        print(response.text)

        return {"status": "success", "answer": response.text}

    except Exception as e:
        print(f"ERROR: {e}")
        return {"error": str(e)}


async def main():
    """Run all tests."""
    print("\n" + "="*60)
    print("GEMINI VIDEO MCP SERVER - TEST SUITE")
    print("="*60)
    print(f"Testing with video: {VIDEO_PATH}")
    print(f"File exists: {os.path.exists(VIDEO_PATH)}")

    # Test 1: Estimation (no API call needed)
    test_estimate()

    # Test 2: Supported formats (no API call needed)
    test_formats()

    # Test 3: Full analysis with Gemini API
    await test_analyze()

    # Test 4: Q&A with Gemini API
    await test_question()

    print("\n" + "="*60)
    print("ALL TESTS COMPLETED")
    print("="*60)


if __name__ == "__main__":
    asyncio.run(main())
