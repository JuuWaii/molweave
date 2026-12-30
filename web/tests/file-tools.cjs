// One keyboard action on the same disclosure a researcher would use.
// Controls on other pages stay directly accessible. Finder and route tests
// still assert visibility and actual focus *before* using any such helper.
module.exports=async function revealFileTool(page,selector) {
  const target=page.locator(selector).first()
  await target.waitFor({state:'attached'})
  if(await page.locator('#start-tools:not([open])').locator(selector).count()) {
    await page.locator('#start-tools > summary').press('Enter')
    await page.waitForSelector('#start-tools[open] > summary')
  }
  await target.waitFor({state:'visible'})
}
