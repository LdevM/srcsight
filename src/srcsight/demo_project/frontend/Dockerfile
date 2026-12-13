FROM node:22-alpine
WORKDIR /web
COPY . .
RUN npm ci
EXPOSE 3000
CMD ["npm", "run", "dev", "--", "--host"]
