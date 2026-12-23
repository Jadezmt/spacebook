# SpaceBook — Shared Space Booking System

A cloud-native shared space booking platform that allows users to discover, reserve, and check into shared spaces such as study rooms, meeting rooms, and gym slots.

## Tech Stack

| Layer        | Technology                          |
|--------------|-------------------------------------|
| Frontend     | React (Vite), hosted on S3          |
| API Layer    | AWS API Gateway (Lambda Proxy)      |
| Compute      | AWS Lambda (Python 3.12)            |
| Database     | AWS DynamoDB (with GSI for search)  |
| File Storage | AWS S3 (pre-signed URLs)            |
| IaC          | AWS CDK (TypeScript)                |

## Project Structure

```
├── frontend/                # React frontend (Vite)
│   ├── src/
│   │   ├── components/      # Reusable UI components
│   │   ├── pages/           # Page components (Home, Spaces, Login, etc.)
│   │   ├── data/            # Mock data (for fallback)
│   │   └── config.js        # API URL config (reads from .env)
│   ├── .env.example         # Environment variable template
│   └── package.json
│
├── backend/                 # AWS CDK + Lambda microservices
│   ├── bin/app.ts           # CDK app entry point
│   ├── lib/spacebook-stack.ts  # Infrastructure stack
│   ├── services/
│   │   ├── user/            # User microservice (register, login, profile, update)
│   │   └── space/           # Space microservice (CRUD, search, photo upload)
│   ├── cdk.json
│   └── package.json
```

## Getting Started

### Prerequisites

- Node.js >= 20
- AWS CLI configured with valid credentials
- AWS CDK CLI (`npm install -g aws-cdk`)

### Backend Setup

```bash
cd backend
npm install
npx cdk bootstrap   # first time only
npx cdk deploy
```

After deploy, note the `ApiUrl` output — you'll need it for the frontend.

### Frontend Setup

```bash
cd frontend
npm install
```

Create a `.env` file in the `frontend/` directory with the API URL from the CDK deploy output:

```
VITE_API_URL=https://your-api-id.execute-api.us-west-2.amazonaws.com/prod
```

Start the dev server:

```bash
npm run dev
```

Open http://localhost:5173 in your browser.

## API Endpoints

### User Service

| Method | Endpoint              | Description         |
|--------|-----------------------|---------------------|
| POST   | `/users/register`     | Register new user   |
| POST   | `/users/login`        | Login               |
| GET    | `/users/{userId}`     | Get user profile    |
| PUT    | `/users/{userId}`     | Update user profile |

### Space Service

| Method | Endpoint                        | Description              |
|--------|---------------------------------|--------------------------|
| GET    | `/spaces`                       | List all spaces          |
| POST   | `/spaces`                       | Create a space           |
| GET    | `/spaces/{spaceId}`             | Get space details        |
| PUT    | `/spaces/{spaceId}`             | Update a space           |
| DELETE | `/spaces/{spaceId}`             | Delete a space           |
| GET    | `/spaces/{spaceId}/upload-url`  | Get S3 pre-signed URL    |

Query parameters for `GET /spaces`:
- `type` — filter by space type (e.g., `Study Room`, `Meeting Room`, `Gym Slot`)
- `search` — search by name

## AWS Resources

- **DynamoDB Tables**: `SpaceBook-Users`, `SpaceBook-Spaces`
- **S3 Bucket**: `spacebook-photos-{accountId}`
- **Lambda Functions**: One per API endpoint (10 total)
- **API Gateway**: Single REST API with CORS enabled

## User Roles

All users are assigned the `user` role by default on registration. The `role` field is backend-controlled and cannot be set by the client.

### Promoting a user to admin

**Option 1: AWS Console**

1. Go to the DynamoDB console and open the `SpaceBook-Users` table
2. Find the user by their `userId` or search by email via the `EmailIndex` GSI
3. Edit the item and change the `role` field from `"user"` to `"admin"`

**Option 2: AWS CLI**

```bash
aws dynamodb update-item \
  --table-name SpaceBook-Users \
  --key '{"userId": {"S": "YOUR_USER_ID"}}' \
  --update-expression "SET #r = :r" \
  --expression-attribute-names '{"#r": "role"}' \
  --expression-attribute-values '{":r": {"S": "admin"}}'
```

Replace `YOUR_USER_ID` with the target user's ID.

After updating, the user must **log out and log back in** for the change to take effect (the role is returned in the login response and cached in the browser).

