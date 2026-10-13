FROM nginx:alpine

COPY docker/nginx.conf /etc/nginx/conf.d/default.conf
COPY index.html /usr/share/nginx/html/index.html
COPY css/ /usr/share/nginx/html/css/
COPY js/ /usr/share/nginx/html/js/
COPY MonitorProjetos_logo.png MonitorProjetos_logo_login.png hcp-gestao-logo.png /usr/share/nginx/html/