const {chromium} = require('C:/Users/Administrator/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright');
const {pathToFileURL} = require('url');
const path = require('path');
(async()=>{
  const browser=await chromium.launch({channel:'msedge',headless:true});
  try{
    const page=await browser.newPage({viewport:{width:1600,height:1000},deviceScaleFactor:1});
    for(const [part,name] of [['web_teleop','原版手动控制面板.png'],['gpt_operator','原版模型交互面板.png']]){
      const file=path.join(__dirname,'show_harness_runtime','upstream','gumi',part,'static','index.html');
      await page.goto(pathToFileURL(file).href);
      await page.waitForTimeout(1200);
      const output=path.join(__dirname,name);
      await page.screenshot({path:output,fullPage:true});
      console.log(JSON.stringify({part,output,title:await page.title(),scope:'unaltered original HTML, offline; no camera or robot backend connected'}));
    }
  }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
