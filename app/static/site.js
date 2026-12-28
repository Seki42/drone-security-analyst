// Fixed synthetic geometry. Positions represent zones, never measured object coordinates.
export const anchors = {
  'Perimeter': [14, 80], 'Loading Bay': [33, 60], 'Main Gate': [55, 87],
  'Parking': [81, 78], 'Garage': [74, 38],
};

export function drawSite(canvas) {
  const c = canvas.getContext('2d');
  const scale = 2;
  canvas.width = 1000 * scale;
  canvas.height = 410 * scale;
  c.scale(scale, scale);
  let seed = 7349;
  function random() {
    seed = seed * 16807 % 2147483647;
    return seed / 2147483647;
  }
  const project = (x, y, z = 0) => [x + (y - 260) * .29, y * .76 - (x - 500) * .135 + 5 - z];
  function shape(points, fill, width = 0) {
    c.beginPath();
    for (const point of points) c.lineTo(...project(...point));
    if (width) {
      c.lineWidth = width;
      c.strokeStyle = fill;
      c.stroke();
    } else {
      c.closePath();
      c.fillStyle = fill;
      c.fill();
    }
  }
  function rect(x, y, w, h, color, z = 0) {
    shape([[x,y,z],[x+w,y,z],[x+w,y+h,z],[x,y+h,z]], color);
  }
  function box(x, y, w, h, height, color, z = 0) {
    const top = z + height;
    rect(x + 5, y + height * .6, w, h, '#070b10a0', z);
    shape([[x+w,y,z],[x+w,y+h,z],[x+w,y+h,top],[x+w,y,top]], '#202c34');
    shape([[x,y+h,z],[x+w,y+h,z],[x+w,y+h,top],[x,y+h,top]], '#37444c');
    rect(x, y, w, h, color, top);
  }
  function glow(x, y, z, size, color) {
    const [u,v] = project(x,y,z);
    const gradient = c.createRadialGradient(u,v,0,u,v,size);
    gradient.addColorStop(0,color);
    gradient.addColorStop(1,'transparent');
    c.fillStyle = gradient;
    c.fillRect(u-size,v-size,size*2,size*2);
  }
  function tree(x,y,r) {
    const [u,v] = project(x,y);
    c.fillStyle = '#050b0dc0';
    c.beginPath();
    c.ellipse(u+7,v+6,r*1.2,r*.95,0,0,2*Math.PI);
    c.fill();
    for (let i=0;i<26;i++) {
      const a=random()*Math.PI*2, d=random()*r;
      const light = Math.round(14+random()*19-12*Math.sin(a));
      c.fillStyle = 'rgb('+light+','+(light+15)+','+(light+14)+')';
      c.beginPath();
      c.arc(u+Math.cos(a)*d,v+Math.sin(a)*d*.83-5,r*(.15+random()*.27),0,2*Math.PI);
      c.fill();
    }
  }
  function warehouse(x,y,w,h,height,bays) {
    box(x,y,w,h,height,'#839098');
    rect(x+3,y+3,w-6,h-6,'#53626d',height);
    for(let i=4;i<w-4;i+=4) {
      rect(x+i,y+4,2,h-8,random()>.2?'#61717d':'#586773',height);
      rect(x+i,y+4,.7,h-8,'#889196',height);
    }
    for(let j=16;j<h-25;j+=43) {
      rect(x+3,y+j,w-6,2,'#39444c',height);
      for(let i=20;i<w-46;i+=66) {
        box(x+i,y+j+10,36,8,2,'#273842',height);
        rect(x+i,y+j+10,36,1,'#91a2ab',height+2);
        for(let k=0;k<36;k+=9) rect(x+i+k,y+j+10,1,8,'#677c85',height+2);
      }
    }
    for(let i=0;i<3;i++) {
      box(x+18+i*25,y+h-33,18,19,5,'#98a2a6',height);
      rect(x+20+i*25,y+h-30,13,13,'#374047',height+5);
      for(let j=0;j<5;j++) rect(x+20+i*25,y+h-30+j*2,13,1,'#66727a',height+5);
    }
    const bayW=(w-44)/bays;
    for(let i=0;i<bays;i++) {
      const u=x+22+i*bayW, v=y+h, dh=height*.68;
      shape([[u,v],[u+bayW*.69,v],[u+bayW*.69,v,dh],[u,v,dh]],'#111b22');
      for(let j=1;j<dh-2;j+=3) rect(u+3,v,bayW*.69-6,1.6,'#2a3840',j);
      rect(u-2,v,2,54,'#bf9a56');
      rect(u+bayW*.69,v,2,54,'#bf9a56');
      rect(u-3,v-2,bayW*.73,6,'#758086',dh+2);
      rect(u+5,v+3,7,1,'#ffe9b4',dh+1);
      glow(u+9,v+3,dh+1,22,'#ffe9b452');
      glow(u+11,v+13,0,38,'#ffde941f');
    }
  }

  rect(-500,-400,2100,1300,'#1a292c');
  rect(-300,495,1650,120,'#364048');
  rect(65,-30,920,487,'#4c575e');
  rect(70,-26,910,476,'#303a41');
  rect(475,424,120,112,'#333e44');
  for(let x=-200;x<1300;x+=42) rect(x,551,22,2,'#adb0a1');
  for(let x=90;x<940;x+=22) rect(x,321,12,1.4,'#b4b6aa');
  for(let y=-90;y<304;y+=22) rect(607,y,1.5,12,'#aaa996');
  for(let y=341;y<527;y+=26) rect(534,y,1.8,13,'#c4ad79');
  for(let x=486;x<578;x+=9) rect(x,378,4,17,'#a4ada9');
  for(let x=675;x<945;x+=27) {
    rect(x,347,2,47,'#9bacac');
    rect(x,402,2,40,'#9bacac');
    rect(x+6,348,14,3,'#b0a583');
  }
  rect(675,393,245,1.5,'#9bacac');
  rect(675,401,245,1.5,'#9bacac');
  for(let i=0;i<950;i++) {
    const x=random()*1450-220,y=random()*730-120;
    if(y < 455 && (x<46 || x>1002 || y < -50)) tree(x,y,5+random()*17);
  }
  for(let x=110;x<470;x+=29) tree(x,415,9+random()*6);
  for(let x=93;x<955;x+=16) {
    if(x<470 || x>596) {
      rect(x,455,1.5,1.5,'#8a9596',7);
      shape([[x,455],[x,455,9],[x+16,455,9]],'#839096',.9);
      rect(x,455,16,3,'#17242b');
    }
  }
  for(let i=0;i<22;i++) rect(162+i*12,343,5,18,'#97845c');
  warehouse(137,20,390,211,46,8);
  warehouse(678,62,231,153,35,4);
  warehouse(710,-135,280,148,38,5);
  box(442,419,34,34,19,'#758898');
  box(596,419,34,34,19,'#758898');
  for(const x of [480,545]) {
    rect(x,443,43,3,'#e0c997',6);
    for(let j=0;j<4;j++) rect(x+j*11,443,5,3,'#b9503c',6);
  }
  for(const [x,y] of [[112,329],[450,363],[638,352],[941,314],[486,454],[587,454],[634,160]]) {
    glow(x,y,0,64,'#ffe0a44a');
    shape([[x,y],[x,y,36]],'#919a9c',1.5);
    rect(x-4,y,8,3,'#ffe4ae',36);
    glow(x,y,36,23,'#ffe4ae72');
  }
  // Fine asphalt and roof texture, generated once for this schematic.
  const pixels=c.getImageData(0,0,canvas.width,canvas.height);
  for(let i=0;i<pixels.data.length;i+=4) {
    const n=(random()-.5)*15;
    for(let j=0;j<3;j++) pixels.data[i+j]+=n;
  }
  c.putImageData(pixels,0,0);
}
