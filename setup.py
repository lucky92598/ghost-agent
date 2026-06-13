"""
Minimal setup.py for Alpine Linux / iSH compatibility.
No build system extensions, no binary extensions.
"""
from setuptools import find_packages, setup

setup(
    name="ghost-agent",
    version="0.1.0",
    description="TUI LLM harness for iSH / Alpine Linux",
    author="Ghost Agent Contributors",
    url="https://github.com/ghost-agent/ghost-agent",
    packages=find_packages(),
    python_requires=">=3.8",
    install_requires=[],  # zero external runtime dependencies
    extras_require={
        "dev": ["pytest"],
    },
    entry_points={
        "console_scripts": [
            "ghost=ghost.cli:main",
        ],
    },
    classifiers=[
        "Environment :: Console :: Curses",
        "Operating System :: POSIX :: Linux",
        "Programming Language :: Python :: 3",
        "Topic :: Terminals",
    ],
)
