# PetClinic Workload Generator

This workload generator fires HTTP requests against local Spring PetClinic microservices and simulates a normal, peak, and cooldown traffic profile.

## Setup

1. Install Python dependencies:
   ```bash
   pip install -r requirements.txt
   ```

## Run

1. Start the PetClinic microservices via Docker Compose.
2. Run the workload generator:
   ```bash
   python run_workload.py
   ```

3. To use a different configuration file:
   ```bash
   python run_workload.py --config path/to/workload-config.json
   ```

## Configuration

The generator reads `workload-config.json` dynamically. It supports:
- `base_url`: target API gateway or service base URL
- `endpoints`: endpoint paths and relative traffic weights
- `scenarios`: normal, peak, and cooldown traffic phases
